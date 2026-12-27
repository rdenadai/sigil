from analyzer_ffi import is_c_pointer, is_c_scalar
from analyzer_classes import ClassField, ClassLayout, ClassMethod
from analyzer_effects import EffectOperations, callable_effect_family, callable_effects
from lexer_core import Token
from parser_ast import Node
from analyzer_scalars import compatible, integer_literal, fits_int32, floating_type, minimum_integer_magnitude, numeric_type, refinement_name, refinement_storage, type_name
from analyzer_symbols import AnalysisIssue, Annotation, Binding, GenericParameters, Signature

export const CORE_EQUATABLE = 'sigil_module_3_std_8_language_4_core___Equatable'
export const CORE_HASHABLE = 'sigil_module_3_std_8_language_4_core___Hashable'
export const CORE_DEFAULT = 'sigil_module_3_std_8_language_4_core___Default'
export const CORE_PARSABLE = 'sigil_module_3_std_8_language_4_core___Parsable'
export const CORE_BOUNDED = 'sigil_module_3_std_8_language_4_core___Bounded'
export const WEAK_TYPE = 'sigil_module_3_std_8_language_4_weak___Weak'

export fn record_static_name(record_name: string, method: string) -> string:
    return `.record.{record_name}.{method}`

# Json has a closed, recursive layout. Its name is the leaf spelling used in its list and map members.
export const JSON_TYPE = 'sigil_module_3_std_7_formats_4_json___Json'
export const JSON_MODULE = 'std.formats.json'
export const FROM_JSON = 'sigil_module_3_std_7_formats_4_json___FromJson'
export const TO_JSON = 'sigil_module_3_std_7_formats_4_json___ToJson'
export const JSON_PAYLOAD = `Union[bool, float64, int64, list[{JSON_TYPE}], map[string, {JSON_TYPE}], string]`

export const MAX_SPECIALIZATION_DEPTH: int64 = 32
export const MAX_SPECIALIZATION_PARTS: int64 = 2000

export class RefinementLayout:
    pub node: Node
    pub canonical: string
    pub kind: string = ''
    pub parent: string = ''
    pub clause: string = ''
    pub builtin_length: bool = false
    pub source_name: string = ''
    pub predicate: Option[Signature] = None
    pub conversion: Option[Signature] = None
    pub parsing: Option[Signature] = None

    fn new(node: Node, canonical: string):
        self.node = node
        self.canonical = canonical
        self.source_name := node.value

export record RecordField:
    name: string
    kind: string
    has_default: bool
    mutable: bool = false

export record CloneProblem:
    note: string
    help: string = ''
    derived_field: bool = false

export record OrderProblem:
    note: string = ''
    help: string = ''

export record DerivedField:
    owner: string
    name: string
    kind: string
    open: bool

export class RecordLayout:
    pub name: string
    pub source_name: string
    pub token: Token
    pub generics: GenericParameters
    pub fields: list[RecordField] = []
    pub c_layout: bool = false
    pub invariants: list[Node] = []
    pub methods: map[string, ClassMethod] = {}
    pub static_methods: map[string, Signature] = {}
    pub parents: list[string] = []
    positions: map[string, int64] = {}

    fn new(name: string, token: Token, generics: GenericParameters, source_name: string = ''):
        self.name = name
        self.source_name = source_name == '' ? name : source_name
        self.token = token
        self.generics = generics

    pub fn field(self, name: string) -> Option[RecordField]:
        let position = self.positions.get(name, -1)
        return position < 0 ? None : self.fields.get(position)

    pub fn add(self, entry: RecordField) -> None:
        self.positions.set(entry.name, self.fields.len())
        self.fields.append(entry)

export class EnumLayout:
    pub name: string
    pub source_name: string
    pub generics: GenericParameters
    pub variants: list[string] = []
    pub records: map[string, string] = {}

    fn new(name: string, source_name: string, generics: GenericParameters):
        self.name = name
        self.source_name = source_name
        self.generics = generics

    pub fn add(self, variant: string, record_name: string) -> None:
        self.variants.append(variant)
        self.records.set(variant, record_name)

class AppliedRecord:
    pub base: string
    pub arguments: list[string]
    pub depth: int64
    pub parts: int64

    fn new(base: string, arguments: list[string], depth: int64, parts: int64):
        self.base = base
        self.arguments = arguments
        self.depth = depth
        self.parts = parts

export class RecordLayouts:
    pub ordered: list[RecordLayout] = []
    pub local_enums: list[EnumLayout] = []
    positions: map[string, int64] = {}
    pub protocols: map[string, RecordLayout] = {}
    pub local_protocols: set[string] = {}
    protocol_aliases: map[string, string] = {}
    pub class_types: map[string, string] = {}
    pub class_ancestors: map[string, list[string]] = {}
    pub class_layouts: map[string, ClassLayout] = {}
    pub class_generics: map[string, GenericParameters] = {}
    pub class_bases: map[string, list[string]] = {}
    pub native_handles: set[string] = {}
    pub refinements: map[string, RefinementLayout] = {}
    refinement_declarations: map[string, RefinementLayout] = {}
    pub allow_open_weak: bool = false
    applications: map[string, AppliedRecord] = {}
    finite: set[string] = {}
    empty_bindings: map[string, string] = {}
    pub prelude: map[string, Node] = {}
    pub effect_names: map[string, string] = {}
    aliases: map[string, string] = {}
    named_types: map[string, Node] = {}
    resolved_names: map[string, string] = {}
    resolving_names: set[string] = {}
    union_aliases: map[string, string] = {}
    foreign_layouts: map[string, RecordLayout] = {}
    enums: map[string, EnumLayout] = {}
    variant_owners: map[string, EnumLayout] = {}

    pub fn install_json() -> None:
        let items = self.apply_type('list', [JSON_TYPE])
        let entries = self.apply_type('map', ['string', JSON_TYPE])
        let payload = self.union_type(['bool', 'float64', 'int64', items, entries, 'string'])
        let _ = self.apply_type('Option', [payload])
        self.resolved_names.set('Json', JSON_TYPE)

    pub fn named_type(self, name: string) -> bool:
        return self.named_types.get(name) is not None or self.resolved_names.get(name) is not None

    pub fn import_named_type(self, name: string, kind: string, source: RecordLayouts) -> None:
        self.import_type(kind, source)
        self.resolved_names.set(name, kind)
        if self.base(kind) == 'Union':
            self.union_aliases.set(kind, name)
        else if not kind.starts_with('.refined.') and self.get(kind) is RecordLayout:
            self.aliases.set(name, self.base(kind))

    pub fn declare_alias(self, node: Node) -> None:
        self.named_types.set(node.value, node)

    pub fn alias_type(self, name: string) -> Result[string, AnalysisIssue]:
        let cached = self.resolved_names.get(name)
        if cached is string:
            return Ok(cached)
        let declaration = self.named_types.get(name)
        if declaration is not Node:
            return Ok('')
        if self.resolving_names.contains(name):
            let reason = declaration.kind == 'RefinementDeclaration' ? 'it is its own base' : 'it names itself'
            return Err(AnalysisIssue { token: declaration.token, code: 'E0400', message: `The type '{name}' has no end: {reason}` })
        self.resolving_names.add(name)
        let base = self.annotation(declaration.children.get(0))
        let refinement = self.refinement_declarations.get(name)
        let resolved = refinement is RefinementLayout ? self.resolve_refinement(refinement, base) : base
        let _ = self.resolving_names.remove(name)
        let fixed = match resolved:
            Ok(kind) => kind
            Err(_) => None
        if fixed is string:
            self.resolved_names.set(name, fixed)
            if self.base(fixed) == 'Union':
                self.union_aliases.set(fixed, name)
        return resolved

    pub fn contains(self, name: string) -> bool:
        return self.get(name) is not None

    pub fn get(self, name: string) -> Option[RecordLayout]:
        let base = self.base(refinement_storage(name))
        let canonical = self.aliases.get(base, base)
        let position = self.positions.get(canonical, -1)
        return position < 0 ? self.foreign_layouts.get(canonical) : self.ordered.get(position)

    pub fn declare(self, name: string, token: Token, generics: GenericParameters, qualified: string = '') -> None:
        let canonical = qualified == '' ? name : qualified
        self.positions.set(canonical, self.ordered.len())
        self.ordered.append(RecordLayout(canonical, token, generics, name))
        if canonical != name:
            self.aliases.set(name, canonical)

    pub fn import_alias(self, alias: string, kind: string, source: RecordLayouts) -> None:
        self.import_type(kind, source)
        if self.protocols.get(kind) is RecordLayout:
            self.protocol_aliases.set(alias, kind)
            return
        self.aliases.set(alias, kind)
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                self.aliases.set(`{alias}.{variant}`, enumeration.records.get(variant, ''))

    pub fn import_type(self, kind: string, source: RecordLayouts) -> None:
        if kind.starts_with('.refined.'):
            if self.refinements.get(kind) is None:
                let refinement = source.refinements.get(kind)
                if refinement is RefinementLayout:
                    self.refinements.set(kind, refinement)
                    self.import_type(refinement.parent, source)
                    self.import_type(refinement_storage(kind), source)
            return
        let shape = source.applications.get(kind)
        if shape is AppliedRecord and self.applications.get(kind) is None:
            self.applications.set(kind, shape)
            for argument in shape.arguments:
                self.import_type(argument, source)
        let base = self.base(kind)
        let imported_protocol = source.protocols.get(base)
        if imported_protocol is RecordLayout and self.protocols.get(base) is None:
            self.protocols.set(base, imported_protocol)
            for parent in imported_protocol.parents:
                self.import_type(parent, source)
            for field in imported_protocol.fields:
                self.import_type(field.kind, source)
            for method in imported_protocol.methods.values():
                self.import_type(method.signature.return_type, source)
                for parameter in method.signature.parameter_types:
                    self.import_type(parameter, source)
        if source.native_handles.contains(base):
            self.native_handles.add(base)
        if self.enums.get(base) is None:
            let enumeration = source.enum_type(base)
            if enumeration is EnumLayout:
                self.enums.set(base, enumeration)
                for variant in enumeration.variants:
                    let record_name = enumeration.records.get(variant, '')
                    self.variant_owners.set(record_name, enumeration)
                    self.import_type(record_name, source)
        if self.positions.get(base, -1) >= 0 or self.foreign_layouts.get(base) is not None:
            return
        let layout = source.get(base)
        if layout is RecordLayout:
            self.foreign_layouts.set(base, layout)
            for field in layout.fields:
                self.import_type(field.kind, source)

    pub fn declare_enum(self, name: string, canonical: string, generics: GenericParameters) -> EnumLayout:
        let enumeration = EnumLayout(canonical, name, generics)
        self.enums.set(canonical, enumeration)
        self.aliases.set(name, canonical)
        self.local_enums.append(enumeration)
        return enumeration

    pub fn enum_type(self, name: string) -> Option[EnumLayout]:
        let base = self.base(name)
        return self.enums.get(self.aliases.get(base, base))

    pub fn add_variant(self, enumeration: EnumLayout, variant: string, record_name: string) -> None:
        self.variant_owners.set(record_name, enumeration)
        enumeration.add(variant, record_name)

    pub fn owner_of_variant(self, name: string) -> Option[EnumLayout]:
        return self.variant_owners.get(self.aliases.get(name, name))

    pub fn declare_protocol(self, name: string, token: Token, generics: GenericParameters, display: string = '',
                            qualified: string = '') -> None:
        if qualified != '':
            self.local_protocols.add(qualified)
        if qualified != '' and qualified != name:
            self.protocols.set(qualified, RecordLayout(qualified, token, generics, name))
            self.protocol_aliases.set(name, qualified)
        else:
            self.protocols.set(name, RecordLayout(display == '' ? name : display, token, generics))

    pub fn protocol_layout(self, kind: string) -> Option[RecordLayout]:
        let base = self.base(kind)
        return self.protocols.get(self.protocol_aliases.get(base, base))

    pub fn value_protocol_name(self, name: string) -> string:
        let canonical = self.protocol_aliases.get(name)
        if canonical is string:
            return canonical
        if self.protocols.get(name) is not None or self.class_types.get(name) is not None or self.get(name) is not None or self.enum_type(name) is not None:
            return name
        let builtin = match name:
            'Equatable' => CORE_EQUATABLE
            'Hashable' => CORE_HASHABLE
            _ => ''
        return self.protocols.get(builtin) is RecordLayout ? builtin : name

    pub fn read_bound(self, node: Node, scope: GenericParameters, owner: Token) -> Result[string, AnalysisIssue]:
        let alias = try self.alias_type(node.value)
        let name = alias == '' ? node.value : alias
        let declared = self.protocol_layout(name)
        if declared is RecordLayout:
            let expected = declared.generics.names.len()
            let supplied = node.children.len()
            if expected != supplied:
                if supplied == 0:
                    return Err(AnalysisIssue { token: owner, code: 'E0372', message: `Generic protocol bound '{name}' expects {expected} argument(s), got {supplied}` })
                return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Generic type '{name}' expects {expected} argument(s), got {supplied}` })
            let kinds: list[string] = []
            for argument in node.children:
                kinds.append(try self.annotation(argument, scope.names, scope.aliases))
            return Ok(self.apply_type(self.protocol_aliases.get(name, name), kinds))
        let compound = owner.line == node.token.line and owner.column == node.token.column
        if (compound and (self.class_types.get(name) is not None or self.contains(name) or
                          self.enum_type(name) is not None or node.token.kind != 'IDENTIFIER')):
            return Err(AnalysisIssue { token: node.token, code: 'E0372', message: `Type bound '{type_source(node)}' is not a protocol` })
        if node.children.len() == 0 and builtin_protocol(name) and (self.prelude.len() == 0 or self.prelude.get(name) is not None):
            return Ok(name)
        if name.contains('.') or name in ['Default', 'Parsable', 'Bounded', 'Closeable', 'Iterable', 'Reversible', 'Container', 'Indexable', 'Collection', 'Sequence', 'row']:
            return Err(AnalysisIssue { token: node.token, code: '', message: '' })
        if node.children.len() > 0:
            return Err(AnalysisIssue { token: node.token, code: 'E0361', message: `Unknown generic type '{name}'` })
        return Err(AnalysisIssue { token: owner, code: 'E0361', message: `Unknown protocol bound '{name}'` })

    pub fn covers(self, kind: string, required: string, active: GenericParameters) -> bool:
        if kind.slice(0, 1) != '$' or active.bounds.len() == 0:
            return false
        let name = kind.slice(1, kind.len())
        let bounds = active.bounds.get(name)
        if bounds is list[string]:
            for bound in bounds:
                if self.extends_protocol(bound, required):
                    return true
                if required == 'Comparable':
                    let layout = self.protocol_layout(bound)
                    if layout is RecordLayout and self.is_order_requirement(layout):
                        return true
        return false

    fn extends_protocol(self, provided: string, expected: string) -> bool:
        return self.protocol_ancestor(provided, expected) != ''

    fn protocol_ancestor(self, provided: string, expected: string, match_family: bool = false) -> string:
        let seen: set[string] = {}
        let pending = [provided]
        loop pending.len() > 0:
            let current = pending.pop() ?? provided
            let actual_core = self.core_equality_name(current)
            let expected_core = self.core_equality_name(expected)
            if (current == expected or match_family and self.base(current) == expected or
                actual_core != '' and (actual_core == expected_core or actual_core == 'Hashable' and expected_core == 'Equatable')):
                return current
            if seen.contains(current):
                continue
            seen.add(current)
            let layout = self.protocol_layout(current)
            if layout is RecordLayout and layout.parents.len() > 0:
                let bindings = self.bindings(layout, current)
                for parent in layout.parents:
                    pending.append(self.substitute(parent, bindings))
        return ''

    pub fn infer_protocol_arguments(self, generics: GenericParameters, known: map[string, string], active: GenericParameters) -> None:
        if known.len() == generics.names.len() or generics.bounds.len() == 0:
            return
        for _ in 0..generics.bounds.len():
            let previous = known.len()
            for name in generics.names:
                let actual = known.get(`${name}`, '')
                if actual == '':
                    continue
                let required = generics.bounds.get(name, [])
                if required.len() == 1:
                    let kind = self.substitute(required.get(0), known)
                    self.infer_protocol_application(kind, actual, generics, known, active)
            if known.len() == previous or known.len() == generics.names.len():
                return

    fn infer_protocol_application(self, kind: string, actual: string, scope: GenericParameters,
                                  known: map[string, string], active: GenericParameters) -> None:
        if not kind.contains('$') or self.arguments(kind).len() == 0:
            return
        let required = self.protocol_layout(kind)
        if required is not RecordLayout:
            return
        let provided = actual.starts_with('$') ? active.bounds.get(actual.slice(1, actual.len()), []) : [actual]
        for bound in provided:
            let applied = self.protocol_ancestor(bound, required.name, match_family=true)
            if applied != '':
                let inferred: map[string, string] = {}
                let _ = self.infer(kind, applied, known, inferred)
                for name in scope.names:
                    let key = `${name}`
                    let value = inferred.get(key, '')
                    if value != '' and known.get(key, '') == '':
                        known.set(key, value)
                return
        let concrete = self.class_layouts.get(self.base(actual))
        if concrete is not ClassLayout:
            return
        let substitutions = self.bindings(required, kind)
        let found: map[string, string] = {}
        for name in required.methods.keys():
            let expected = required.methods.get(name)
            if expected is not ClassMethod or expected.is_static or expected.signature.generics.names.len() != 0:
                continue
            for ancestor in concrete.order:
                let owner = self.class_layouts.get(ancestor)
                if owner is not ClassLayout:
                    continue
                let given = owner.methods.get(name)
                if given is not ClassMethod:
                    continue
                if given.is_static or given.signature.generics.names.len() != 0:
                    break
                let arguments = self.class_bindings(self.class_as(actual, ancestor))
                let expected_types = expected.signature.parameter_types
                let provided_types = given.signature.parameter_types
                if expected_types.len() != provided_types.len():
                    break
                for index in 0..expected_types.len():
                    let wanted = self.substitute(expected_types.get(index), substitutions)
                    let provided = self.substitute(provided_types.get(index), arguments)
                    let _ = self.infer(wanted, provided, known, found)
                let wanted = self.substitute(expected.signature.return_type, substitutions)
                let provided = self.substitute(given.signature.return_type, arguments)
                let _ = self.infer(wanted, provided, known, found)
                break
        for name in scope.names:
            let key = `${name}`
            let value = found.get(key, '')
            if value != '' and known.get(key, '') == '':
                known.set(key, value)

    pub fn bounded_field(self, kind: string, field: string, active: GenericParameters) -> string:
        let bounds = active.bounds.get(kind.slice(1, kind.len()))
        if bounds is list[string]:
            for bound in bounds:
                if bound == 'Error' and field == 'message':
                    return 'string'
                let required_layout = self.protocol_layout(bound)
                if required_layout is RecordLayout:
                    let entry = required_layout.field(field)
                    if entry is RecordField:
                        return self.substitute(entry.kind, self.bindings(required_layout, bound))
        return ''

    pub fn validate_bounds(self, generics: GenericParameters, bindings: map[string, string], active: GenericParameters, token: Token) -> Option[AnalysisIssue]:
        if generics.bounds.len() == 0:
            return None
        for name in generics.names:
            let actual = bindings.get(`${name}`, '')
            let bounds = generics.bounds.get(name)
            if actual != '' and bounds is list[string]:
                for bound in bounds:
                    let required = self.substitute(bound, bindings)
                    let reason = self.conformance(actual, required, active)
                    if reason != '':
                        if required in ['Cloneable', 'sigil_module_3_std_8_language_4_core___Cloneable']:
                            let copy = self.clone_problem(actual, active)
                            if copy is CloneProblem and copy.derived_field and self.class_layouts.get(self.base(actual)) is ClassLayout:
                                return AnalysisIssue { token: token, code: 'E0304',
                                    message: `'{self.shown(actual, source_types=true)}' has no 'clone'`,
                                    note: copy.note, help: copy.help }
                        if required == 'Hashable' and self.has_core_method(actual, 'equals') and self.root_method(actual, 'hash') is None:
                            let owner = self.class_layouts.get(self.base(actual))
                            if owner is ClassLayout:
                                let declaration = '`fn hash(self) -> int64`'
                                return AnalysisIssue { token: token, code: 'E0304',
                                    message: `Protocol 'Hashable' requires method 'hash'`,
                                    help: `Declare {declaration} in '{owner.node.value}'` }
                        return AnalysisIssue { token: token, code: 'E0304', message: reason }
        return None

    pub fn type_bound_issue(self, kind: string, active: GenericParameters, token: Token) -> Option[AnalysisIssue]:
        if kind == JSON_TYPE:
            return None
        if self.applications.len() == 0:
            return None
        let shape = self.applications.get(kind)
        if shape is AppliedRecord:
            for argument in shape.arguments:
                let issue = self.type_bound_issue(argument, active, token)
                if issue is not None:
                    return issue
            if shape.base == WEAK_TYPE:
                let target = shape.arguments.get(0)
                if (target != '' and self.class_generics.get(self.base(target)) is None and
                    not (self.allow_open_weak and target.starts_with('$'))):
                    let shown = self.shown(target, source_types=true)
                    return AnalysisIssue { token: token, code: 'E0372',
                        message: `A Weak refers to an object of a class, not to {shown}`,
                        help: 'Put the value in a field of a class, and refer to its object' }
            let parameters = self.class_generics.get(shape.base)
            if parameters is GenericParameters and parameters.bounds.len() > 0:
                return self.validate_bounds(parameters, self.class_bindings(kind), active, token)
            let owner = self.get(shape.base)
            if owner is RecordLayout and owner.generics.bounds.len() > 0:
                return self.validate_bounds(owner.generics, self.bindings(owner, kind), active, token)
        return None

    fn is_order_requirement(self, layout: RecordLayout) -> bool:
        let method = layout.methods.get('compare')
        return (method is ClassMethod and not method.is_static and method.signature.parameter_types == ['$Self'] and
                method.signature.return_type == 'int32')

    pub fn has_primitive_static(self, kind: string) -> bool:
        return kind in ['bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']

    pub fn builtin_json_reader(self, kind: string) -> string:
        if kind == JSON_TYPE:
            return 'json_from_json'
        if kind in ['none', 'bool', 'byte', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']:
            return `{kind}_from_json`
        let shape = self.base(kind)
        if shape in ['list', 'Option'] or shape == 'map' and self.arguments(kind).get(0) == 'string':
            let family = shape == 'Option' ? 'option' : shape
            return `{family}_from_json`
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout and enumeration.generics.names.len() == 0:
            for name in enumeration.variants:
                let member = self.get(enumeration.records.get(name, ''))
                if member is not RecordLayout or member.fields.len() != 0:
                    return ''
            return 'enum_from_json'
        return ''

    fn conformance(self, actual: string, required: string, active: GenericParameters, visited: set[string] = {}) -> string:
        if visited.contains(required):
            return ''
        visited.add(required)
        let protocol_name = self.base(required)
        if actual.slice(0, 1) == '$':
            return self.covers(actual, required, active) ? '' : bound_failure(actual, protocol_name)
        if self.protocol_layout(actual) is not None:
            let expected = self.protocol_layout(self.value_protocol_name(required))
            if expected is RecordLayout:
                for method in expected.methods.values():
                    for parameter in method.signature.parameter_types:
                        if parameter.contains('$Self'):
                            return bound_failure(self.shown(actual), protocol_name)
            return self.extends_protocol(actual, required) ? '' : bound_failure(self.shown(actual), protocol_name)
        let layout = self.get(actual)
        let required_layout = self.protocol_layout(required)
        if self.is_callable_kind(actual):
            return bound_failure(self.shown(actual), protocol_name)
        let object_layout = self.class_layouts.get(self.base(actual))
        if protocol_name == CORE_DEFAULT and (self.has_primitive_static(actual) or
                actual == 'none' or self.base(actual) in ['Option', 'list', 'map', 'set']):
            return ''
        if protocol_name == CORE_PARSABLE and (self.has_primitive_static(actual) or self.refinements.get(actual) is not None):
            return ''
        if protocol_name == CORE_BOUNDED and self.has_primitive_static(actual) and actual not in ['bool', 'string']:
            return ''
        if protocol_name == TO_JSON and self.accepts(JSON_TYPE, actual):
            return ''
        if protocol_name in [FROM_JSON, TO_JSON]:
            let name = protocol_name == FROM_JSON ? 'from_json' : 'to_json'
            if layout is RecordLayout:
                let routine = layout.static_methods.get(name)
                if routine is Signature:
                    let failure = self.validate_bounds(routine.generics, self.bindings(layout, actual), active, routine.token)
                    return failure is AnalysisIssue ? failure.message : ''
            if self.builtin_json_reader(actual) != '':
                let shape = self.base(actual)
                if actual != JSON_TYPE and shape in ['list', 'map', 'Option']:
                    let element = self.arguments(actual).get(shape == 'map' ? 1 : 0)
                    return self.conformance(element, required, active, {})
                return ''
        if protocol_name == 'Cloneable' or protocol_name == 'sigil_module_3_std_8_language_4_core___Cloneable':
            if self.clone_problem(actual, active) is None:
                return ''
            if object_layout is ClassLayout and self.root_method(actual, 'clone') is None:
                return `Protocol 'Cloneable' requires method 'clone'`
            return bound_failure(self.shown(actual), 'Cloneable')
        if required_layout is RecordLayout:
            if required_layout.parents.len() > 0:
                let bindings = self.bindings(required_layout, required)
                for parent in required_layout.parents:
                    let failure = self.conformance(actual, self.substitute(parent, bindings), active, visited)
                    if failure != '':
                        return failure
            if (object_layout is not ClassLayout and required_layout.fields.len() == 0 and
                required_layout.methods.len() == 1 and self.is_order_requirement(required_layout) and
                self.orderable(actual, active)):
                return ''
            if object_layout is ClassLayout:
                let fields = self.check_class_fields(object_layout, actual, required_layout, required)
                return fields != '' ? fields : self.check_class_methods(object_layout, actual, required_layout, required)
            let has_methods = self.provides_equality_requirements(actual, required_layout, active)
            if layout is RecordLayout:
                if required_layout.methods.len() > 0 and not has_methods and not self.record_static_methods(layout, actual, required_layout, required):
                    return `Record '{layout.source_name}' cannot conform to protocol '{required_layout.source_name}' with methods`
                return self.check_fields(layout, actual, required_layout, required)
            if has_methods and required_layout.fields.len() == 0:
                return ''
            return bound_failure(actual, required_layout.source_name)
        if protocol_name in ['Error', 'sigil_module_3_std_8_language_4_core___Error']:
            if object_layout is ClassLayout:
                let shape = RecordLayout('Error', object_layout.node.token, GenericParameters())
                shape.add(RecordField { name: 'message', kind: 'string', has_default: false })
                return self.check_class_fields(object_layout, actual, shape, 'Error')
            if layout is RecordLayout:
                let core = self.protocol_layout('sigil_module_3_std_8_language_4_core___Error')
                if core is RecordLayout:
                    return self.check_fields(layout, actual, core, 'sigil_module_3_std_8_language_4_core___Error')
                let member = layout.field('message')
                if member is None:
                    return `Protocol 'Error' requires field 'message'`
                if member is RecordField and self.substitute(member.kind, self.bindings(layout, actual)) == 'string':
                    return ''
                return `Protocol 'Error' field 'message' has incompatible type`
            return bound_failure(actual, protocol_name)
        if object_layout is ClassLayout and protocol_name == 'Comparable':
            if self.orderable(actual, active):
                return ''
            return self.has_core_method(actual, 'compare') ? bound_failure(self.shown(actual), protocol_name) :
                   `Protocol 'Comparable' requires method 'compare'`
        if protocol_name == 'Comparable' and self.base(actual) in ['tuple', 'tuple...'] and self.orderable(actual, active):
            return ''
        if protocol_name == 'Stringable' or protocol_name == 'Equatable':
            return ''
        let accepts = match protocol_name:
            'Hashable' => self.hashable(actual, active, 0)
            'Comparable' => numeric_type(actual) and actual != 'complex' or actual in ['string', 'char']
            'Sized' => actual == 'string' or self.base(actual) == 'list'
            'Addable' => numeric_type(actual) or actual == 'string'
            'Subtractable' => numeric_type(actual)
            'Multipliable' => numeric_type(actual)
            'Divisible' => floating_type(actual)
            'Negatable' => numeric_type(actual)
            _ => false
        if accepts:
            return ''
        if layout is RecordLayout:
            return `Record '{layout.name}' cannot conform to protocol '{protocol_name}' with methods`
        return bound_failure(actual, protocol_name)

    pub fn protocol_bindings(self, layout: RecordLayout, kind: string, receiver: string) -> map[string, string]:
        let bound: map[string, string] = {'$Self': receiver}
        for name, argument in self.bindings(layout, kind):
            bound.set(name, argument)
        return bound

    fn check_class_methods(self, layout: ClassLayout, actual: string, required_layout: RecordLayout, required: string) -> string:
        let expected = self.protocol_bindings(required_layout, required, actual)
        for name in required_layout.methods.keys():
            let requirement = required_layout.methods.get(name)
            if requirement is not ClassMethod:
                continue
            let owner_kind = ''
            let implementation: Option[ClassMethod] = None
            for ancestor in layout.order:
                let owner = self.class_layouts.get(ancestor)
                if owner is ClassLayout:
                    let member = owner.methods.get(name)
                    if member is ClassMethod:
                        implementation := member
                        owner_kind := self.class_as(actual, ancestor)
                        break
            if implementation is not ClassMethod:
                return `Protocol '{required_layout.source_name}' requires method '{name}'`
            if implementation.is_static != requirement.is_static:
                let dispatch = requirement.is_static ? 'static' : 'non-static'
                return `Protocol '{required_layout.name}' requires a {dispatch} method '{name}'`
            let wanted = requirement.signature
            let given = implementation.signature
            if given.blocking and not wanted.blocking:
                return `Protocol '{required_layout.source_name}' method '{name}' adds effects`
            for effect_name in given.effects:
                if not wanted.effects.contains(effect_name):
                    return `Protocol '{required_layout.source_name}' method '{name}' adds effects`
            let binding = self.class_bindings(owner_kind)
            let mismatch = `Protocol '{required_layout.source_name}' method '{name}' has incompatible signature`
            if wanted.parameters.len() != given.parameters.len() or given.generics.names.len() != 0:
                return mismatch
            for index in 0..wanted.parameters.len():
                let wanted_type = self.substitute(wanted.parameter_types.get(index), expected)
                let given_type = self.substitute(given.parameter_types.get(index), binding)
                let takes_base = wanted.parameter_types.get(index) == '$Self' and self.class_as(actual, self.base(given_type)) == given_type
                if (wanted_type != given_type and not takes_base) or wanted.parameters.get(index).value != given.parameters.get(index).value:
                    return mismatch
            if self.substitute(wanted.return_type, expected) != self.substitute(given.return_type, binding):
                return mismatch
        return ''

    fn check_class_fields(self, layout: ClassLayout, actual: string, required_layout: RecordLayout, required: string) -> string:
        let expected = self.bindings(required_layout, required)
        for field in required_layout.fields:
            let received = ''
            let mutable = false
            for ancestor in layout.order:
                let owner = self.class_layouts.get(ancestor)
                if owner is not ClassLayout:
                    continue
                let entry = owner.fields.get(field.name)
                if entry is ClassField:
                    received := self.substitute(entry.kind, self.class_bindings(self.class_as(actual, ancestor)))
                    mutable := not entry.constant
                    break
            if received == '':
                return `Protocol '{required_layout.name}' requires field '{field.name}'`
            if received != self.substitute(field.kind, expected):
                return `Protocol '{required_layout.name}' field '{field.name}' has incompatible type`
            if field.mutable and not mutable:
                return `Protocol '{required_layout.name}' field '{field.name}' must be mutable`
        return ''

    fn check_fields(self, layout: RecordLayout, actual: string, required_layout: RecordLayout, required: string) -> string:
        let expected_types = self.bindings(required_layout, required)
        let actual_types = self.bindings(layout, actual)
        for field in required_layout.fields:
            let received = layout.field(field.name)
            if received is None:
                return `Protocol '{required_layout.name}' requires field '{field.name}'`
            if received is RecordField and self.substitute(received.kind, actual_types) != self.substitute(field.kind, expected_types):
                return `Protocol '{required_layout.name}' field '{field.name}' has incompatible type`
        return ''

    pub fn hashable(self, kind: string, active: GenericParameters, depth: int64, open_field: bool = false) -> bool:
        if kind.starts_with('.refined.'):
            return self.hashable(refinement_storage(kind), active, depth, open_field)
        if depth >= 32:
            return false
        if self.protocol_layout(kind) is RecordLayout:
            return true
        if kind.slice(0, 1) == '$':
            # A field of an open record has no concrete storage type yet.
            return open_field or self.covers(kind, CORE_HASHABLE, active)
        let shape = self.base(kind)
        if self.class_layouts.get(shape) is not None:
            if self.root_method(kind, 'equals') is None:
                return true
            if not self.has_core_method(kind, 'equals') or not self.has_core_method(kind, 'hash'):
                return false
            let owner = self.root_method(kind, 'hash')
            return owner is not ClassLayout or self.derived_hash_problem(kind, owner, active, depth, open_field) == ''
        if shape == 'array':
            return self.hashable(self.arguments(kind).get(0), active, depth + 1, open_field)
        if shape in ['Option', 'Result', 'tuple', 'tuple...', 'Union']:
            for part in self.arguments(kind):
                if not self.hashable(part, active, depth + 1, open_field):
                    return false
            return true
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let layout = self.get(enumeration.records.get(variant, ''))
                if layout is RecordLayout:
                    let bound = self.bindings(layout, kind)
                    for entry in layout.fields:
                        if not self.hashable(self.substitute(entry.kind, bound), active, depth + 1, open_field):
                            return false
            return true
        let layout = self.get(kind)
        if layout is RecordLayout:
            let bound = self.bindings(layout, kind)
            for entry in layout.fields:
                if not self.hashable(self.substitute(entry.kind, bound), active, depth + 1, true):
                    return false
            return true
        return numeric_type(kind) or kind == 'string' or kind == 'bool' or kind == 'none' or kind == 'char'

    pub fn base(self, kind: string) -> string:
        if self.applications.len() == 0:
            return kind
        let shape = kind.starts_with('.refined.tuple%') ? refinement_storage(kind) : kind
        return match self.applications.get(shape):
            applied: AppliedRecord => applied.base
            None => kind

    pub fn junction(self, kind: string) -> bool:
        return self.base(kind) in ['any', 'all']

    pub fn contains_junction(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return false
        if self.junction(kind):
            return true
        for part in self.arguments(kind):
            if self.contains_junction(part):
                return true
        return false

    pub fn holds_task(self, kind: string, seen: set[string] = {}) -> bool:
        let family = self.base(kind)
        if family == 'Task':
            return true
        if seen.contains(kind) or self.is_callable_kind(kind):
            return false
        seen.add(kind)
        for part in self.arguments(kind):
            if self.holds_task(part, seen):
                return true
        let layout = self.get(kind)
        if layout is RecordLayout:
            let types = self.bindings(layout, kind)
            for field in layout.fields:
                if self.holds_task(self.substitute(field.kind, types), seen):
                    return true
        let enumeration = self.enum_type(kind)
        if enumeration is EnumLayout:
            for variant in enumeration.variants:
                let symbol = self.get(enumeration.records.get(variant, ''))
                if symbol is RecordLayout:
                    let applied = self.apply_type(symbol.name, self.arguments(kind))
                    if self.holds_task(applied, seen):
                        return true
        return false

    pub fn junction_printable(self, kind: string) -> bool:
        let family = self.base(kind)
        if self.junction(kind) or family == 'tuple':
            for part in self.arguments(kind):
                if (family == 'tuple' and part == 'none') or not self.junction_printable(part):
                    return false
            return true
        return kind in ['none', 'bool', 'byte', 'char', 'complex', 'float32', 'float64', 'int8', 'int32', 'int64', 'string']

    pub fn junction_retype(self, kind: string, place: string) -> bool:
        if kind == place:
            return true
        if numeric_type(kind) and numeric_type(place):
            return self.accepts(place, kind)
        let family = self.base(kind)
        if self.junction(kind) and family == self.base(place):
            for part in self.arguments(kind):
                let supported = false
                for target in self.arguments(place):
                    if (part != 'none' or part == target) and self.junction_retype(part, target):
                        supported := true
                        break
                if not supported:
                    return false
            return true
        if family == self.base(place) and family in ['list', 'set', 'map', 'Option', 'Result', 'tuple', 'array']:
            let source = self.arguments(kind)
            let dest = self.arguments(place)
            if source.len() != dest.len():
                return false
            for index in 0..source.len():
                if not self.junction_retype(source.get(index), dest.get(index)):
                    return false
            return true
        return kind == 'none' and self.base(place) == 'Option'

    pub fn arguments(self, kind: string) -> list[string]:
        let shape = kind.starts_with('.refined.tuple%') ? refinement_storage(kind) : kind
        return match self.applications.get(shape):
            applied: AppliedRecord => applied.arguments
            None => []

    pub fn has_open_enum(self, kind: string) -> bool:
        if kind == JSON_TYPE:
            return false
        let arguments = self.arguments(kind)
        if self.enum_type(kind) is not None and arguments.contains('Unknown'):
            return true
        for argument in arguments:
            if self.has_open_enum(argument):
                return true
        return false

    pub fn growing_enum_field(self, kind: string, owner: EnumLayout) -> bool:
        if kind == JSON_TYPE:
            return false
        let arguments = self.arguments(kind)
        if self.base(kind) == owner.name and owner.generics.names.len() > 0:
            let bound: map[string, string] = {}
            for index in 0..arguments.len():
                bound.set(`${owner.generics.names.get(index)}`, arguments.get(index))
            if self.grows_recursively(owner.generics.names, bound):
                return true
        for argument in arguments:
            if self.growing_enum_field(argument, owner):
                return true
        return false

    pub fn has_complex_list(self, kind: string) -> bool:
        let shape = self.applications.get(kind)
        if shape is AppliedRecord:
            if shape.base in ['list', 'set', 'map', 'array']:
                for item in shape.arguments:
                    if self.contains_complex(item, {}):
                        return true
            if shape.base in ['Option', 'Result', 'tuple', 'Union']:
                for argument in shape.arguments:
                    if self.has_complex_list(argument):
                        return true
        return false
