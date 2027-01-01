from coverage_sites import CoveragePlan
from analyzer_scalars import refinement_storage
import std.formats.encoding as encoding
from analyzer_classes import ClassLayout, ClassMethod
from analyzer_ffi import is_c_callback, is_c_pointer
from analyzer_records import RecordLayouts, EnumLayout, RecordField, RecordLayout, JSON_TYPE, JSON_PAYLOAD, MAX_SPECIALIZATION_DEPTH, MAX_SPECIALIZATION_PARTS
from analyzer_symbols import Annotation, GenericParameters, ProtocolWitness, Signature, SpecializedCall
from codegen_defaults import DefaultExpression
from codegen_objects import LoweredClass, specialize_class
from codegen_protocols import LoweredProtocol, PROTOCOL_VALUE
from codegen_records import LoweredRecord, record_templates, record_type
from source_unit import CompileUnit

export fn integer_width(kind: string) -> int64:
    return match kind:
        'bool' => 1
        'byte' => 8
        'int8' => 8
        'int32' => 32
        'char' => 32
        'int64' => 64
        _ => kind.starts_with('.refined.') ? integer_width(refinement_storage(kind)) : 0

export fn element_operations(kind: string) -> string:
    return `.sigil.element.{encoding.hex(encoding.utf8(kind))}`

export fn function_symbol(scope: string, name: string) -> string:
    let qualified = `{scope}:{name}`
    return name == 'main' ? '@main' : `@sigil_{encoding.hex(encoding.utf8(qualified))}`

export fn floating(kind: string) -> bool:
    return kind in ['float32', 'float64'] or (kind.starts_with('.refined.') and floating(refinement_storage(kind)))

export fn scalar(kind: string) -> bool:
    return integer_width(kind) > 0 or floating(kind) or kind == 'string' or kind.starts_with('.refined.string.')

export fn width(kind: string) -> int64:
    return match kind:
        'float32' => 32
        'float64' => 64
        'string' => 64
        _ => integer_width(kind)

export fn list_element(kind: string) -> string:
    return kind.starts_with('list[') and kind.ends_with(']') ? kind.slice(5, kind.len() - 1) : ''

export fn junction_kind(kind: string) -> bool:
    return kind in ['any', 'all'] or kind.ends_with(']') and (kind.starts_with('any[') or kind.starts_with('all['))

export fn junction_parts(kind: string) -> list[string]:
    return junction_kind(kind) and kind.ends_with(']') ? type_arguments(kind, 4) : []

export fn c_callback_parts(kind: string) -> list[string]:
    return is_c_callback(kind) and kind.ends_with(']') ? type_arguments(kind, 4) : []

export fn array_parts(kind: string) -> list[string]:
    return kind.starts_with('array[') and kind.ends_with(']') ? type_arguments(kind, 6) : []

export fn set_element(kind: string) -> string:
    return kind.starts_with('set[') and kind.ends_with(']') ? kind.slice(4, kind.len() - 1) : ''

export fn map_parts(kind: string) -> list[string]:
    return kind.starts_with('map[') and kind.ends_with(']') ? type_arguments(kind, 4) : []

export fn task_result(kind: string) -> string:
    return kind.starts_with('Task[') and kind.ends_with(']') ? kind.slice(5, kind.len() - 1) : ''

export fn element_storage_type(kind: string) -> string:
    return refinement_storage(kind) == 'bool' ? 'i8' : scalar_llvm_type(kind)

export fn option_part(kind: string) -> string:
    if kind == JSON_TYPE:
        return JSON_PAYLOAD
    return kind.starts_with('Option[') and kind.ends_with(']') ? kind.slice(7, kind.len() - 1) : ''

export fn sum_parts(kind: string) -> list[string]:
    let payload = option_part(kind)
    if payload != '':
        return [payload]
    if not kind.starts_with('Result[') or not kind.ends_with(']'):
        return []
    return type_arguments(kind, 7)

export fn union_parts(kind: string) -> list[string]:
    return kind.starts_with('Union[') and kind.ends_with(']') ? type_arguments(kind, 6) : []

export fn tagged_parts(kind: string) -> list[string]:
    return kind.starts_with('Union[') ? union_parts(kind) : sum_parts(kind)

export fn tuple_parts(kind: string) -> list[string]:
    let storage = refinement_storage(kind)
    return fixed_tuple_kind(storage) and storage.ends_with(']') ? type_arguments(storage, 6) : []

export fn fixed_tuple_kind(kind: string) -> bool:
    return kind.starts_with('tuple[') or kind.starts_with('.refined.tuple%5B') or kind.starts_with('Entry[')

export fn variadic_tuple_element(kind: string) -> string:
    let storage = kind.starts_with('.refined.tuple%2E') ? refinement_storage(kind) : kind
    return storage.starts_with('tuple...[') and storage.ends_with(']') ? storage.slice(9, storage.len() - 1) : ''

fn type_arguments(kind: string, start: int64) -> list[string]:
    let parts: list[string] = []
    let depth = 0
    let index = start
    let first = start
    loop index < kind.len() - 1:
        let part = kind.slice(index, index + 1)
        if part == '[':
            depth += 1
        else if part == ']':
            depth -= 1
        else if depth == 0 and part == ',':
            parts.append(kind.slice(first, index).trim())
            first := index + 1
        index += 1
    if first < index:
        parts.append(kind.slice(first, index).trim())
    return parts

# A concrete type may have been built in a different module's type table.
fn finite_specialization(kind: string) -> bool:
    let depth: int64 = 0
    let parts: int64 = 1
    for index in 0..kind.len():
        let symbol = kind.slice(index, index + 1)
        if symbol == '[':
            depth += 1
            if depth > MAX_SPECIALIZATION_DEPTH:
                return false
            if kind.slice(index + 1, index + 2) != ']':
                parts += 1
        else if symbol == ']':
            depth -= 1
        else if symbol == ',':
            parts += 1
        if parts > MAX_SPECIALIZATION_PARTS:
            return false
    return true

fn layout_bindings(kind: string, bracket: int64, parameters: list[string]) -> Option[map[string, string]]:
    let arguments = bracket < 0 ? [] : type_arguments(kind, bracket + 1)
    if arguments.len() != parameters.len() or (bracket >= 0 and (kind.contains('$') or not finite_specialization(kind))):
        return None
    let bindings: map[string, string] = {}
    for index in 0..arguments.len():
        bindings.set(`${parameters.get(index)}`, arguments.get(index))
    return bindings

export fn iterator_element(kind: string) -> string:
    return kind.starts_with('Iterator[') and kind.ends_with(']') ? kind.slice(9, kind.len() - 1) : ''

export fn matrix_element_kind(kind: string) -> string:
    return kind.starts_with('Matrix[') and kind.ends_with(']') ? kind.slice(7, kind.len() - 1) : ''

export const CALLABLE_VALUE = '{ ptr, ptr }'
export const COMPLEX_VALUE = '{ double, double }'

export fn callable_kind(kind: string) -> bool:
    return (kind.starts_with('Callable[') or kind.starts_with('PureCallable[') or kind.starts_with('Callable!') or
            kind.starts_with('Lambda[') or kind.starts_with('fn:'))

export fn callable_parts(kind: string) -> list[string]:
    if not callable_kind(kind):
        return []
    let bracket = kind.find('[') ?? -1
    return bracket >= 0 and kind.ends_with(']') ? type_arguments(kind, bracket + 1) : []

export class FunctionSpecialization:
    pub label: string
    pub signature: Signature
    pub bindings: map[string, string]
    pub arguments: list[string] = []
    pub receiver: string = ''
    pub method: Option[ClassMethod] = None
    pub precondition: bool = false

    fn new(label: string, signature: Signature, bindings: map[string, string]):
        self.label = label
        self.signature = signature
        self.bindings = bindings

export class MethodDispatch:
    pub label: string
    pub receiver: string
    pub signature: Signature
    pub arguments: list[string]
    pub from_super: bool
    pub targets: map[string, string] = {}
    pub effectful_targets: set[string] = {}

    fn new(label: string, receiver: string, signature: Signature, arguments: list[string], from_super: bool):
        self.label = label
        self.receiver = receiver
        self.signature = signature
        self.arguments = arguments
        self.from_super = from_super

export class MethodDispatchTarget:
    pub dispatch: MethodDispatch
    pub layout: LoweredClass

    fn new(dispatch: MethodDispatch, layout: LoweredClass):
        self.dispatch = dispatch
        self.layout = layout

# What a function variable can hold, for a frame that calls it without knowing
# its writes. Only values whose type requests an effect are listed.
export class FunctionValue:
    pub kind: string
    pub module_name: string
    # The pointer that the value holds, and the name of the definition behind it.
    pub pointer: string
    pub definition: string
    # What a frame runs. None when no frame can run the value.
    pub routine: Option[Signature] = None
    # Set for a lambda and a local function.
    pub captures: Option[CapturedValues] = None
    # Set for a method value: its receiver type, method and dispatch target.
    pub receiver: string = ''
    pub method: string = ''
    pub dispatched: string = ''

    fn new(kind: string, module_name: string, pointer: string, definition: string):
        self.kind = kind
        self.module_name = module_name
        self.pointer = pointer
        self.definition = definition

export record CapturedValues:
    names: list[string]
    kinds: list[string]
    shape: string

# A routine that calls a function value from the frames of one handler.
export class PendingDispatch:
    pub routine: Signature
    pub label: string
    pub root: string
    pub keys: list[string]
    pub effects: set[string]
    pub operations: list[Signature]
    pub emitted: set[string]

    fn new(routine: Signature, label: string, root: string, keys: list[string], effects: set[string], operations: list[Signature], emitted: set[string]):
        self.routine = routine
        self.label = label
        self.root = root
        self.keys = keys
        self.effects = effects
        self.operations = operations
        self.emitted = emitted

export class LoweredTypes:
    pub testing: bool = false
    # The source map of a run with coverage; its code has probes.
    pub coverage: Option[CoveragePlan] = None
    records: map[string, LoweredRecord] = {}
    record_sources: map[string, LoweredRecord] = {}
    pub pending_records: list[LoweredRecord] = []
    objects: map[string, LoweredClass] = {}
    object_sources: map[string, ClassLayout] = {}
    concrete_sources: map[string, ClassLayout] = {}
    pub pending_objects: list[LoweredClass] = []
    pub has_multiple_inheritance: bool = false
    pub field_names: list[string] = []
    pub field_entries: map[string, int64] = {}
    pub modules: map[string, CompileUnit] = {}
    enum_sources: map[string, EnumLayout] = {}
    pub enums: map[string, EnumLayout] = {}
    pub file_handles: set[string] = {}
    pub native_handles: map[string, string] = {}
    pub worker_program: bool = false
    protocols: map[string, LoweredProtocol] = {}
    protocol_modules: map[string, string] = {}
    pub witnesses: map[string, ProtocolWitness] = {}
    pub protocol_class_tests: set[string] = {}
    enum_modules: map[string, string] = {}
    pub annotation_indices: map[string, map[string, Annotation]] = {}
    pub specialization_indices: map[string, map[string, SpecializedCall]] = {}
    pub specializations: list[FunctionSpecialization] = []
    pub function_values: list[FunctionValue] = []
    function_value_labels: set[string] = {}
    pub pending_dispatches: list[PendingDispatch] = []
    specialization_labels: set[string] = {}
    pub method_dispatches: list[MethodDispatch] = []
    pub pending_method_targets: list[MethodDispatchTarget] = []
    method_dispatch_labels: set[string] = {}
    pub defaults: list[DefaultExpression] = []
    default_labels: set[string] = {}
    pub text_types: list[string] = []
    text_labels: set[string] = {}

    fn new(units: list[CompileUnit]):
        self.record_sources := record_templates(units)
        for unit in units:
            self.modules.set(unit.analysis.module_name, unit)
            self.worker_program := self.worker_program or unit.analysis.module_name == 'std.concurrent.worker'
            for layout in unit.analysis.class_order:
                self.object_sources.set(layout.name, layout)
                if layout.bases.len() > 1:
                    self.has_multiple_inheritance := true
            for layout in unit.analysis.records.local_enums:
                self.enum_sources.set(layout.name, layout)
                self.enum_modules.set(layout.name, unit.analysis.module_name)
                if layout.generics.names.len() == 0:
                    self.enums.set(layout.name, layout)
            for name, layout in unit.analysis.records.protocols:
                if layout.generics.names.len() == 0:
                    if self.protocols.get(name) is None:
                        self.protocols.set(name, LoweredProtocol(layout, name))
                else if unit.analysis.records.local_protocols.contains(name):
                    self.protocol_modules.set(name, unit.analysis.module_name)
            for handle_kind in unit.analysis.records.native_handles:
                if handle_kind == 'sigil_module_3_std_5_files_2_io___FileHandle':
                    self.file_handles.add(handle_kind)
                else if handle_kind == 'sigil_module_3_std_6_system_7_process___Child':
                    self.native_handles.set(handle_kind, 'process_child')
                else if handle_kind == 'sigil_module_3_std_6_system_7_process___Pipe':
                    self.native_handles.set(handle_kind, 'stream')
                else if handle_kind.starts_with('sigil_module_3_std_10_concurrent_6_worker___'):
                    let prefix = 'sigil_module_3_std_10_concurrent_6_worker___'
                    self.native_handles.set(handle_kind, handle_kind.slice(prefix.len(), handle_kind.len()).lower())
                else if handle_kind == 'sigil_module_3_std_6_system_6_shared___SharedBuffer':
                    self.native_handles.set(handle_kind, 'shared_buffer')
                else if handle_kind == 'sigil_module_3_std_4_data_6_sqlite___Connection':
                    self.native_handles.set(handle_kind, 'sqlite_connection')
                else if handle_kind == 'sigil_module_3_std_4_data_6_sqlite___Request':
                    self.native_handles.set(handle_kind, 'sqlite_request')
                else if handle_kind == 'sigil_module_3_std_8_language_4_weak___Cell':
                    self.native_handles.set(handle_kind, 'weak_cell')
                else if handle_kind == 'sigil_module_3_std_5_files_6_digest___State':
                    self.native_handles.set(handle_kind, 'digest_state')
                else if handle_kind == 'sigil_module_3_std_5_files_4_gzip___Stream':
                    self.native_handles.set(handle_kind, 'gzip_stream')
                else if handle_kind == 'sigil_module_3_std_7_network_3_net___TcpStream':
                    self.native_handles.set(handle_kind, 'stream')
                else if handle_kind == 'sigil_module_3_std_7_network_3_net___TcpListener':
                    self.native_handles.set(handle_kind, 'listener')
                else if handle_kind == 'sigil_module_3_std_5_files_7_archive_6_shared___Packer':
                    self.native_handles.set(handle_kind, 'archive_packer')
        if self.has_multiple_inheritance:
            let names: set[string] = {}
            for source in self.object_sources.values():
                for field in source.fields.keys():
                    names.add(field)
            for name in names:
                self.field_names.append(name)
            self.field_names.sort()
            for index in 0..self.field_names.len():
                self.field_entries.set(self.field_names.get(index), index)
        for name, template in self.record_sources:
            if template.parameters.len() == 0:
                self.records.set(name, template)
                self.pending_records.append(template)
        for layout in self.protocols.values():
            self.include_protocol_parents(layout)

    pub fn has_protocols(self) -> bool:
        return self.protocols.len() != 0 or self.protocol_modules.len() != 0

    fn include_protocol_parents(self, layout: LoweredProtocol) -> None:
        let pending: list[string] = []
        for parent in layout.source.parents:
            pending.append(parent)
        let seen: set[string] = {}
        loop pending.len() > 0:
            let parent = pending.pop() ?? ''
            if not seen.add(parent):
                continue
            let ancestor = self.protocol_layout(parent)
            if ancestor is LoweredProtocol and not layout.parents.contains(ancestor.name):
                layout.parents.append(ancestor.name)
                for above in ancestor.source.parents:
                    pending.append(above)

    pub fn protocol_layout(self, kind: string) -> Option[LoweredProtocol]:
        let existing = self.protocols.get(kind)
        if existing is LoweredProtocol:
            return existing
        let bracket = kind.find('[') ?? -1
        if bracket < 0:
            return None
        let base = kind.slice(0, bracket)
        let module_name = self.protocol_modules.get(base)
        if module_name is not string:
            return None
        let unit = self.modules.get(module_name)
        if unit is not CompileUnit:
            return None
        let records = unit.analysis.records
        let template = records.protocol_layout(base)
        if template is not RecordLayout:
            return None
        let bindings = layout_bindings(kind, bracket, template.generics.names)
        if bindings is not map[string, string]:
            return None
        let concrete = RecordLayout(kind, template.token, GenericParameters(), template.source_name)
        # The interface can expose only members whose ABI is known at the use site.
        for field in template.fields:
            let placed = records.substitute(field.kind, bindings)
            if not placed.contains('.associated'):
                concrete.add(RecordField { ...field, kind: placed })
        for name, method in template.methods:
            let written = method.signature
            let parameters: list[string] = []
            for parameter in written.parameter_types:
                parameters.append(records.substitute(parameter, bindings))
            let result = records.substitute(written.return_type, bindings)
            if result.contains('.associated') or ','.join(parameters).contains('.associated'):
                continue
            let signature = Signature(name, written.token, written.parameters, parameters, result, written.body, written.generics)
            signature.asynchronous := written.asynchronous
            signature.effects := written.effects
            signature.module_name := written.module_name
            if written.class_bindings.len() == 0:
                signature.class_bindings := bindings
            else:
                for variable, argument in written.class_bindings:
                    signature.class_bindings.set(variable, records.substitute(argument, bindings))
            signature.default_effects := written.default_effects
            signature.inherited_defaults := written.inherited_defaults
            signature.pure := written.pure
            concrete.methods.set(name, ClassMethod(method.node, signature, method.is_static, method.public, method.explicit_self))
        for parent in template.parents:
            concrete.parents.append(records.substitute(parent, bindings))
        let layout = LoweredProtocol(concrete, kind)
        self.protocols.set(kind, layout)
        self.include_protocol_parents(layout)
        return layout

    pub fn enum_layout(self, kind: string) -> Option[EnumLayout]:
        let known = self.enums.get(kind)
        if known is EnumLayout:
            return known
        let bracket = kind.find('[') ?? -1
        if bracket < 0:
            return None
        let source = self.enum_sources.get(kind.slice(0, bracket))
        if source is not EnumLayout:
            return None
        if layout_bindings(kind, bracket, source.generics.names) is None:
            return None
        let layout = EnumLayout(kind, source.source_name, source.generics)
        layout.ordered_by_fields := source.ordered_by_fields
        let suffix = kind.slice(bracket, kind.len())
        let unit = self.modules.get(self.enum_modules.get(source.name, ''))
        if unit is CompileUnit and source.variant_results.len() != 0:
            # The caller can be the only module that has seen this nested
            # application. Solve variant result equations in the owner.
            self.register_argument_type(unit.analysis.records, kind)
        for variant in source.variants:
            let record_name = source.records.get(variant, '')
            if unit is CompileUnit and source.variant_results.contains(variant):
                let arguments = unit.analysis.records.variant_arguments(source, variant, kind)
                layout.add(variant, arguments is list[string] ? `{record_name}[{', '.join(arguments)}]` : '')
            else:
                layout.add(variant, `{record_name}{suffix}`)
        self.enums.set(kind, layout)
        return layout

    pub fn record_layout(self, kind: string) -> Option[LoweredRecord]:
        if kind.starts_with('.refined.'):
            return self.record_layout(refinement_storage(kind))
        let loaded = self.records.get(kind)
        if loaded is LoweredRecord:
            return loaded
        let bracket = kind.find('[') ?? -1
        let base = bracket < 0 ? kind : kind.slice(0, bracket)
        let template = self.record_sources.get(base)
        if template is not LoweredRecord:
            return None
        let substitutions = layout_bindings(kind, bracket, template.parameters)
        if substitutions is not map[string, string]:
            return None
        let layout = template
        if substitutions.len() > 0:
            let unit = self.modules.get(template.scope)
            if unit is not CompileUnit:
                return None
            let fields: list[RecordField] = []
            for field in template.fields:
                let concrete = unit.analysis.records.substitute(field.kind, substitutions)
                fields.append(RecordField { ...field, kind: concrete })
            layout := LoweredRecord(kind, template.source_name, fields, template.scope)
            layout.defaults := template.defaults
            layout.default_effects := template.default_effects
            layout.has_invariants := template.has_invariants
        self.records.set(kind, layout)
        self.pending_records.append(layout)
        return layout

    pub fn record_specialization_types(self, kind: string, names: list[string]) -> map[string, string]:
        let bracket = kind.find('[') ?? -1
        return layout_bindings(kind, bracket, names) ?? {}

    pub fn has_classes(self) -> bool:
        return self.object_sources.len() != 0

    pub fn is_class_template(self, name: string) -> bool:
        let template = self.object_sources.get(name)
        return template is ClassLayout and template.generics.names.len() > 0

    # A generic class is emitted in the module that declares it. Its arguments
    # can come from a caller that the declaring module does not import.
    fn register_argument_type(self, records: RecordLayouts, kind: string) -> None:
        let bracket = kind.find('[') ?? -1
        let base = bracket < 0 ? kind : kind.slice(0, bracket)
        if bracket >= 0 and kind.ends_with(']'):
            let parts = type_arguments(kind, bracket + 1)
            for part in parts:
                self.register_argument_type(records, part)
            let _ = records.apply_type(base, parts)
        let owner = self.object_sources.get(base)
        if owner is not ClassLayout or records.class_layouts.contains(base):
            return
        let unit = self.modules.get(owner.module_name)
        if unit is not CompileUnit:
            return
        let source = unit.analysis.records
        records.class_layouts.set(base, owner)
        records.class_ancestors.set(base, source.class_ancestors.get(base, []))
        records.class_generics.set(base, owner.generics)
        records.class_bases.set(base, owner.base_types)
        records.import_type(owner.self_kind, source)
        for parent in owner.base_types:
            records.import_type(parent, source)
            self.register_argument_type(records, parent)
        for field in owner.fields.values():
            records.import_type(field.kind, source)
        for method in owner.methods.values():
            records.import_type(method.signature.return_type, source)

    pub fn object_layout(self, kind: string) -> Option[LoweredClass]:
        let loaded = self.objects.get(kind)
        if loaded is LoweredClass:
            return loaded
        let bracket = kind.find('[') ?? -1
        let base = bracket < 0 ? kind : kind.slice(0, bracket)
        let template = self.object_sources.get(base)
        if template is not ClassLayout:
            return None
        let bindings = layout_bindings(kind, bracket, template.generics.names)
        let unit = self.modules.get(template.module_name)
        if unit is not CompileUnit or bindings is not map[string, string]:
            return None
        let records = unit.analysis.records
        if bindings.len() > 0:
            self.register_argument_type(records, kind)
        let concrete = specialize_class(template, kind, bindings, records)
        let projections: map[string, string] = { base: kind }
        for parent in template.base_types:
            let parent_kind = records.substitute(parent, bindings)
            let lowered = self.object_layout(parent_kind)
            if lowered is not LoweredClass:
                return None
            concrete.bases.append(parent_kind)
            for ancestor, projected in lowered.projections:
                projections.set(ancestor, projected)
        for ancestor in template.order:
            concrete.order.append(projections.get(ancestor, ancestor))
        self.concrete_sources.set(kind, concrete)
        let equality_root = ''
        if records.has_core_method(kind, 'equals'):
            let owner = records.root_method(kind, 'equals')
            if owner is ClassLayout:
                equality_root := projections.get(owner.name, owner.name)
        let layout = LoweredClass(concrete, self.concrete_sources, bindings, projections,
                                  equality_root, records.has_core_method(kind, 'hash'))
        self.objects.set(kind, layout)
        self.pending_objects.append(layout)
        for dispatch in self.method_dispatches:
            self.register_method_target(dispatch, layout)
        return layout

    pub fn register_specialization(self, specialization: FunctionSpecialization) -> None:
        if self.specialization_labels.add(specialization.label):
            self.specializations.append(specialization)

    pub fn register_function_value(self, value: FunctionValue) -> None:
        if self.function_value_labels.add(`{value.pointer}{value.dispatched}`):
            self.function_values.append(value)

    pub fn register_method_dispatch(self, dispatch: MethodDispatch) -> None:
        if self.method_dispatch_labels.add(dispatch.label):
            self.method_dispatches.append(dispatch)
            for layout in self.pending_objects:
                self.register_method_target(dispatch, layout)

    fn register_method_target(self, dispatch: MethodDispatch, layout: LoweredClass) -> None:
        if not layout.source.is_abstract and layout.source.order.contains(dispatch.receiver):
            self.pending_method_targets.append(MethodDispatchTarget(dispatch, layout))

    pub fn register_default(self, definition: DefaultExpression) -> None:
        if self.default_labels.add(definition.label):
            self.defaults.append(definition)

    pub fn register_text(self, kind: string) -> None:
        if self.text_labels.add(kind):
            self.text_types.append(kind)

    pub fn reference_family(self, kind: string) -> string:
        if matrix_element_kind(kind) != '':
            return 'matrix'
        if variadic_tuple_element(kind) != '':
            return 'tuple'
        if kind in ['range[int32]', 'range[int64]', 'range[int8]', 'range[byte]']:
            return 'range'
        if kind == 'string' or kind.starts_with('.refined.string.'):
            return 'string'
        if junction_kind(kind):
            return 'junction'
        if list_element(kind) != '':
            return 'list'
        if kind.starts_with('array['):
            return 'array'
        if kind.starts_with('map['):
            return 'map'
        if kind.starts_with('set['):
            return 'set'
        if kind.starts_with('Task['):
            return 'task'
        if iterator_element(kind) != '':
            return 'iterator'
        if kind == 'object' or self.object_layout(kind) is LoweredClass:
            return 'class'
        if self.enum_layout(kind) is EnumLayout:
            return 'enum'
        if self.file_handles.contains(kind):
            return 'file'
        return self.native_handle_family(kind)

    pub fn native_handle_family(self, kind: string) -> string:
        if kind.starts_with('sigil_module_3_std_10_concurrent_6_worker___'):
            let bracket = kind.find('[') ?? kind.len()
            return self.native_handles.get(kind.slice(0, bracket), '')
        return self.native_handles.get(kind, '')

    pub fn available(self, kind: string) -> bool:
        if kind.starts_with('ClassValue['):
            return self.object_layout(kind.slice('ClassValue['.len(), kind.len() - 1)) is LoweredClass
        if kind.starts_with('.refined.'):
            return self.available(refinement_storage(kind))
        if kind == JSON_TYPE:
            return true
        if junction_kind(kind):
            for part in junction_parts(kind):
                if part != 'none' and not self.available(part):
                    return false
            return true
        let element = list_element(kind)
        if element != '':
            return element == 'none' or self.available(element)
        let tuple_element = variadic_tuple_element(kind)
        if tuple_element != '':
            return tuple_element == 'none' or self.available(tuple_element)
        if kind.starts_with('array['):
            let parts = array_parts(kind)
            return parts.len() == 2 and (parts.get(0) == 'none' or self.available(parts.get(0)))
        let key = set_element(kind)
        if key != '':
            return (key == 'none' or self.available(key)) and self.hashable(key)
        let mapping = map_parts(kind)
        if mapping.len() == 2:
            return ((mapping.get(0) == 'none' or self.available(mapping.get(0))) and self.hashable(mapping.get(0)) and
                    (mapping.get(1) == 'none' or self.available(mapping.get(1))))
        let eventual = task_result(kind)
        if eventual != '':
            return eventual == 'none' or self.available(eventual)
        let item = iterator_element(kind)
        if item != '':
            return item == 'none' or self.available(item)
        if callable_kind(kind):
            for part in callable_parts(kind):
                if part != 'none' and not self.available(part):
                    return false
            return true
        if (scalar(kind) or kind == 'complex' or is_c_pointer(kind) or is_c_callback(kind) or self.record_layout(kind) is LoweredRecord or
            self.protocol_layout(kind) is LoweredProtocol or self.reference_family(kind) != ''):
            return true
        if fixed_tuple_kind(kind):
            for part in tuple_parts(kind):
                if part != 'none' and not self.available(part):
                    return false
            return true
        let parts = tagged_parts(kind)
        if parts.len() == 0:
            return false
        for part in parts:
            if part != 'none' and not self.available(part):
                return false
        return true

    pub fn hashable(self, kind: string, payload: bool = false) -> bool:
        if self.reference_family(kind) in ['range', 'matrix', 'junction']:
            return true
        if scalar(kind) or kind in ['none', 'complex'] or self.enum_layout(kind) is EnumLayout or self.protocol_layout(kind) is LoweredProtocol:
            return true
        if kind.starts_with('array['):
            return self.hashable(array_parts(kind).get(0), payload)
        let tuple_element = variadic_tuple_element(kind)
        if tuple_element != '':
            return self.hashable(tuple_element, payload)
        if payload and self.reference_family(kind) in ['list', 'map', 'set']:
            return true
        let layout = self.record_layout(kind)
        if layout is LoweredRecord:
            for field in layout.fields:
                if not self.hashable(field.kind, payload):
                    return false
            return true
        let object_layout = self.object_layout(kind)
        if object_layout is LoweredClass:
            return payload or object_layout.equality_root == '' or (object_layout.has_core_hash and object_layout.method('hash') is ClassMethod)
        let fixed_tuple = fixed_tuple_kind(kind)
        let children = fixed_tuple ? tuple_parts(kind) : tagged_parts(kind)
        if children.len() == 0:
            return fixed_tuple
        for part in children:
            if not self.hashable(part, payload):
                return false
        return true

    pub fn payload_type(self, kind: string) -> string:
        return kind == 'none' ? 'i8' : self.llvm_type(kind)

    pub fn llvm_type(self, kind: string) -> string:
        if kind.starts_with('ClassValue['):
            return 'ptr'
        if kind.starts_with('.refined.'):
            return self.llvm_type(refinement_storage(kind))
        if self.protocol_layout(kind) is LoweredProtocol:
            return PROTOCOL_VALUE
        if callable_kind(kind):
            return CALLABLE_VALUE
        if self.reference_family(kind) != '':
            return 'ptr'
        if fixed_tuple_kind(kind):
            let fields: list[string] = []
            for part in tuple_parts(kind):
                fields.append(self.payload_type(part))
            let members = fields.len() == 0 ? 'i8' : ', '.join(fields)
            return `\{ {members} \}`
        if kind.starts_with('Union['):
            # Each member has its own LLVM field. Inactive slots are always zero.
            let fields = ['i32']
            for part in union_parts(kind):
                fields.append(self.payload_type(part))
            let members = ', '.join(fields)
            return `\{ {members} \}`
        let parts = sum_parts(kind)
        if parts.len() == 1:
            return `\{ i1, {self.payload_type(parts.get(0))} \}`
        if parts.len() == 2:
            return `\{ i8, {self.payload_type(parts.get(0))}, {self.payload_type(parts.get(1))} \}`
        return scalar_llvm_type(kind)

    pub fn element_storage_type(self, kind: string) -> string:
        return kind == 'none' or refinement_storage(kind) == 'bool' ? 'i8' : self.llvm_type(kind)

fn scalar_llvm_type(kind: string) -> string:
    if is_c_pointer(kind) or is_c_callback(kind):
        return 'ptr'
    return match kind:
        'none' => 'void'
        'float32' => 'float'
        'float64' => 'double'
        'complex' => COMPLEX_VALUE
        'string' => 'ptr'
        _ => kind.starts_with('.refined.') ? scalar_llvm_type(refinement_storage(kind)) : width(kind) == 0 ? record_type(kind) : `i{width(kind)}`

fn c_extension(kind: string) -> string:
    return match kind:
        'bool' or 'byte' => 'zeroext'
        'int8' => 'signext'
        _ => ''

export fn c_parameter_type(kind: string) -> string:
    let extension = c_extension(kind)
    let ty = scalar_llvm_type(kind)
    return extension == '' ? ty : `{ty} {extension}`

export fn c_variadic_type(parameters: list[string]) -> string:
    let fixed: list[string] = []
    for kind in parameters:
        fixed.append(kind == 'string' ? 'ptr' : scalar_llvm_type(kind))
    fixed.append('...')
    return `({', '.join(fixed)})`

export fn c_return_type(kind: string) -> string:
    let extension = c_extension(kind)
    let ty = scalar_llvm_type(kind)
    return extension == '' ? ty : `{extension} {ty}`
