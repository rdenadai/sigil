import std.formats.encoding as encoding
from analyzer_classes import ClassField, ClassLayout, ClassMethod
from analyzer_records import RecordLayouts
from analyzer_symbols import GenericParameters, Signature

export const CLASS_SNAPSHOT_SLOT: int64 = 1
export const CLASS_NAME_SLOT: int64 = 2
export const CLASS_TEXT_SLOT: int64 = 3
export const CLASS_EQUALITY_ROOT_SLOT: int64 = 4
export const CLASS_EQUALS_SLOT: int64 = 5
export const CLASS_HASH_SLOT: int64 = 6

export class LoweredClass:
    pub source: ClassLayout
    pub bindings: map[string, string]
    pub projections: map[string, string]
    pub fields: list[ClassField] = []
    pub field_owners: list[string] = []
    pub methods: map[string, ClassLayout] = {}
    pub method_order: list[string] = []
    pub parent_constructor: string = ''
    pub named_dispatch: bool = false
    pub equality_root: string
    pub has_core_hash: bool
    indices: map[string, int64] = {}
    slots: map[string, int64] = {}

    fn new(source: ClassLayout, catalog: map[string, ClassLayout], bindings: map[string, string], projections: map[string, string], equality_root: string, has_core_hash: bool):
        self.source = source
        self.bindings = bindings
        self.projections = projections
        self.equality_root = equality_root
        self.has_core_hash = has_core_hash
        self.named_dispatch := source.bases.len() > 1
        for ancestor in 1..source.order.len():
            let owner = catalog.get(source.order.get(ancestor))
            if owner is ClassLayout:
                if owner.bases.len() > 1:
                    self.named_dispatch := true
                let initializer = owner.methods.get('new')
                if initializer is ClassMethod:
                    if self.parent_constructor == '':
                        self.parent_constructor := owner.name
        let index = source.order.len()
        loop index > 0:
            index -= 1
            let owner = catalog.get(source.order.get(index))
            if owner is ClassLayout:
                for name, field in owner.fields:
                    let prior = self.indices.get(name, -1)
                    if prior < 0:
                        self.indices.set(name, self.fields.len())
                        self.fields.append(field)
                        self.field_owners.append(owner.name)
                    else:
                        self.fields.set(prior, field)
                        self.field_owners.set(prior, owner.name)
                for name, method in owner.methods:
                    if name != 'new' and not method.is_static:
                        if method.signature.generics.names.len() == 0 and self.methods.get(name) is None:
                            self.method_order.append(name)
                            self.slots.set(name, CLASS_HASH_SLOT + self.method_order.len())
                        self.methods.set(name, owner)

    pub fn field_index(self, name: string) -> int64:
        return self.indices.get(name, -1)

    pub fn method(self, name: string) -> Option[ClassMethod]:
        let owner = self.methods.get(name)
        if owner is ClassLayout:
            let method = owner.methods.get(name)
            if method is ClassMethod and method.available:
                return method
        return None

    pub fn method_slot(self, name: string) -> int64:
        return self.slots.get(name, -1)

    pub fn text_method(self) -> Option[ClassLayout]:
        let owner = self.methods.get('to_string')
        if owner is ClassLayout:
            let method = owner.methods.get('to_string')
            if (method is ClassMethod and method.available and not method.is_abstract and not method.signature.asynchronous and
                method.signature.generics.names.len() == 0 and method.signature.parameters.len() == 0 and
                not method.signature.blocking and method.signature.effects.len() == 0 and method.signature.return_type == 'string'):
                return owner
        return None

export fn specialize_class(template: ClassLayout, kind: string, bindings: map[string, string], records: RecordLayouts) -> ClassLayout:
    let concrete = ClassLayout(template.node, kind)
    concrete.module_name := template.module_name
    concrete.self_kind := kind
    concrete.is_abstract := template.is_abstract
    concrete.static_fields := template.static_fields
    concrete.derived_fields := template.derived_fields
    concrete.precondition_owners := template.precondition_owners
    if bindings.len() == 0:
        concrete.fields := template.fields
        concrete.methods := template.methods
        return concrete
    let specialization = records.substitute(template.self_kind, bindings)
    for name, field in template.fields:
        let field_type = records.substitute(field.kind, bindings)
        let specialized_field = ClassField(field.node, field_type, field.initialized, field.constant, field.public)
        specialized_field.initializer_effects := field.initializer_effects
        concrete.fields.set(name, specialized_field)
    for name, method in template.methods:
        let declared = method.signature
        let parameter_types: list[string] = []
        for parameter in declared.parameter_types:
            parameter_types.append(records.substitute(parameter, bindings))
        let returns = records.substitute(declared.return_type, bindings)
        let signature = Signature(declared.name, declared.token, declared.parameters, parameter_types, returns, declared.body, declared.generics)
        signature.asynchronous := declared.asynchronous
        signature.blocking := declared.blocking
        signature.effects := declared.effects
        signature.default_effects := declared.default_effects
        signature.inherited_defaults := declared.inherited_defaults
        signature.generator_element := declared.generator_element
        signature.class_bindings := bindings
        let specialized = ClassMethod(method.node, signature, method.is_static, method.public, method.explicit_self)
        specialized.synthetic := method.synthetic
        specialized.is_abstract := method.is_abstract
        specialized.derived := method.derived
        specialized.available := derived_method_available(records, template, method, specialization)
        concrete.methods.set(name, specialized)
    return concrete

fn derived_method_available(records: RecordLayouts, owner: ClassLayout, method: ClassMethod, kind: string) -> bool:
    if method.signature.name == 'clone' and records.persistent_collection(kind):
        return records.clone_problem(kind, GenericParameters()) is None
    if method.derived == '':
        return true
    let concrete = GenericParameters()
    return match method.signature.name:
        'compare' => records.orderable(kind, concrete)
        'add' or 'subtract' or 'negate' => records.derived_arithmetic_problem(kind, owner, method, concrete) == ''
        'hash' => records.derived_hash_problem(kind, owner, concrete, open_field=false) == ''
        'clone' => records.clone_problem(kind, concrete) is None
        _ => true

export fn class_type(name: string) -> string:
    return `%class.{encoding.hex(encoding.utf8(name))}`

export fn class_symbol(name: string, entry: string) -> string:
    return `@.sigil.class.{encoding.hex(encoding.utf8(name))}.{encoding.hex(encoding.utf8(entry))}`
