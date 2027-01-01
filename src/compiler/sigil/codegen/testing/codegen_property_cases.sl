from analyzer_records import JSON_TYPE, EnumLayout
from analyzer_scalars import integer_literal, refinement_storage
from analyzer_symbols import Signature
from codegen_errors import CodegenError
from codegen_objects import LoweredClass
from codegen_property_refinements import add_refinement
from codegen_protocols import LoweredProtocol
from codegen_records import LoweredRecord
from codegen_types import LoweredTypes, array_parts, callable_kind, element_operations, list_element, map_parts, set_element, sum_parts, tuple_parts, union_parts, variadic_tuple_element

# These numbers and the shape layout are shared with src/runtime/testing/property.h.
const SCALARS = ['none', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']
const SHAPE_LIST: int64 = 11
const SHAPE_SET: int64 = 12
const SHAPE_MAP: int64 = 13
const SHAPE_ARRAY: int64 = 14
const SHAPE_VARIADIC_TUPLE: int64 = 15
const SHAPE_TUPLE: int64 = 16
const SHAPE_OPTION: int64 = 17
const SHAPE_RESULT: int64 = 18
const SHAPE_RECORD: int64 = 20
const SHAPE_NATIVE_UNION: int64 = 22
# Only for the values of rows and cases: a property test does not generate these.
const SHAPE_ENUM: int64 = 23

record PropertyShape:
    number: int64
    parts: list[string] = []
    length: int64 = 0

fn property_shape(kind: string) -> PropertyShape:
    if kind.starts_with('.refined.'):
        return property_shape(refinement_storage(kind))
    let index: int64 = 0
    for candidate in SCALARS:
        index += 1
        if kind == candidate:
            return PropertyShape { number: index }
    let list_item = list_element(kind)
    if list_item != '':
        return PropertyShape { number: SHAPE_LIST, parts: [list_item] }
    let set_item = set_element(kind)
    if set_item != '':
        return PropertyShape { number: SHAPE_SET, parts: [set_item] }
    let map_items = map_parts(kind)
    if map_items.len() == 2:
        return PropertyShape { number: SHAPE_MAP, parts: map_items }
    let dimensions = array_parts(kind)
    if dimensions.len() == 2:
        let length = integer_literal(dimensions.get(1))
        if length is int64:
            return PropertyShape { number: SHAPE_ARRAY, parts: [dimensions.get(0)], length: length }
    let tuple_item = variadic_tuple_element(kind)
    if tuple_item != '':
        return PropertyShape { number: SHAPE_VARIADIC_TUPLE, parts: [tuple_item] }
    if kind.starts_with('tuple['):
        return PropertyShape { number: SHAPE_TUPLE, parts: tuple_parts(kind) }
    let sum = sum_parts(kind)
    if sum.len() == 1 or sum.len() == 2:
        return PropertyShape { number: sum.len() == 1 ? SHAPE_OPTION : SHAPE_RESULT, parts: sum }
    let choices = union_parts(kind)
    if choices.len() > 0:
        return PropertyShape { number: SHAPE_NATIVE_UNION, parts: choices }
    return PropertyShape { number: 0 }

export fn property_type_supported(kind: string, depth: int64 = 0) -> bool:
    let shape = property_shape(kind)
    if shape.number == 0 or depth >= 32:
        return false
    # Its recursive arms descend through collections whose sizes drop with depth.
    if kind == JSON_TYPE:
        return true
    for part in shape.parts:
        if (part == 'none' and shape.number >= SHAPE_LIST and shape.number <= SHAPE_VARIADIC_TUPLE) or not property_type_supported(part, depth + 1):
            return false
    return true

export fn add_shape(lines: list[string], names: map[string, string], prefix: string, kind: string,
             layouts: LoweredTypes, elements: set[string], seen: map[string, string], declarations: map[string, string]) -> Result[string, CodegenError]:
    let earlier = seen.get(kind)
    if earlier is string:
        return Ok(earlier)
    let shape_kind = property_shape(kind)
    let shape = `@{prefix}.shape`
    seen.set(kind, shape)
    let ops = kind == 'none' ? 'null' : `@{element_operations(kind)}`
    if kind != 'none':
        elements.add(kind)
    let parts_kind = shape_kind.parts
    let number = shape_kind.number
    let shown = kind == 'none' ? 'None' : kind
    let object_type = layouts.object_layout(kind)
    if object_type is LoweredClass:
        shown := object_type.source.node.value
    let fields: list[string] = []
    let record_type = layouts.record_layout(kind)
    if record_type is LoweredRecord:
        parts_kind := []
        number := SHAPE_RECORD
        shown := record_type.source_name
        for index in 0..record_type.fields.len():
            let name = `{prefix}.field{index}`
            let field = record_type.fields.get(index)
            names.set(name, field.name)
            fields.append(`ptr @{name}`)
            parts_kind.append(field.kind)
    let enumeration = layouts.enum_layout(kind)
    if enumeration is EnumLayout:
        parts_kind := []
        number := SHAPE_ENUM
        shown := enumeration.source_name
        for index in 0..enumeration.variants.len():
            let variant = enumeration.variants.get(index)
            let name = `{prefix}.variant{index}`
            names.set(name, variant)
            fields.append(`ptr @{name}`)
            parts_kind.append(enumeration.records.get(variant, ''))
    names.set(`{prefix}.type`, shown)
    let parts: list[string] = []
    let offsets: list[string] = []
    for index in 0..parts_kind.len():
        let part = parts_kind.get(index)
        let child = try add_shape(lines, names, `{prefix}.part{index}`, part, layouts, elements, seen, declarations)
        parts.append(`ptr {child}`)
        if number in [SHAPE_TUPLE, SHAPE_OPTION, SHAPE_RESULT, SHAPE_NATIVE_UNION, SHAPE_RECORD]:
            let field = index + (number in [SHAPE_TUPLE, SHAPE_RECORD] ? 0 : 1)
            let ty = layouts.llvm_type(kind)
            offsets.append(`i64 ptrtoint (ptr getelementptr ({ty}, ptr null, i32 0, i32 {field}) to i64)`)
    let children = parts.len() == 0 ? 'null' : `@{prefix}.parts`
    let positions = offsets.len() == 0 ? 'null' : `@{prefix}.offsets`
    let labels = fields.len() == 0 ? 'null' : `@{prefix}.fields`
    if parts.len() > 0:
        lines.append(`{children} = private constant [{parts.len()} x ptr] [{', '.join(parts)}]`)
    if offsets.len() > 0:
        lines.append(`{positions} = private constant [{offsets.len()} x i64] [{', '.join(offsets)}]`)
    if fields.len() > 0:
        lines.append(`{labels} = private constant [{fields.len()} x ptr] [{', '.join(fields)}]`)
    let limit = try add_refinement(lines, names, prefix, kind, layouts, declarations)
    let layout = '{ i64, ptr, ptr, i64, i64, ptr, ptr, ptr, ptr }'
    lines.append(`{shape} = private constant {layout} \{ i64 {number}, ptr {ops}, ptr @{prefix}.type, i64 {shape_kind.length}, i64 {parts.len()}, ptr {children}, ptr {positions}, ptr {labels}, ptr {limit} \}`)
    return Ok(shape)

export fn property_wrapper(label: string, case_index: int64, signature: Signature,
                           layouts: LoweredTypes, constants: map[string, string],
                           declarations: map[string, string], elements: set[string]) -> Result[list[string], CodegenError]:
    declarations.set('sigil_property_generate', 'declare void @sigil_property_generate(ptr, ptr)')
    declarations.set('sigil_property_argument', 'declare void @sigil_property_argument(ptr, ptr, ptr)')
    let lines: list[string] = []
    let shapes: list[string] = []
    let seen: map[string, string] = {}
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        let parameter = signature.parameters.get(index).value
        let prefix = `.sigil.property.{case_index}.{index}`
        constants.set(`{prefix}.name`, parameter)
        shapes.append(try add_shape(lines, constants, prefix, kind, layouts, elements, seen, declarations))
    lines.append(`define internal void {label}.case() \{`)
    lines.append('entry:')
    let arguments: list[string] = []
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        let llvm_type = layouts.payload_type(kind)
        let shape = shapes.get(index)
        lines.append(`    %slot{index} = alloca {llvm_type}`)
        lines.append(`    store {llvm_type} zeroinitializer, ptr %slot{index}`)
        if signature.test_generators.get(index) is None:
            lines.append(`    call void @sigil_property_generate(ptr {shape}, ptr %slot{index})`)
        else if kind == 'none':
            lines.append(`    call void {label}.generator.{index}()`)
        else:
            lines.append(`    %drawn{index} = call {llvm_type} {label}.generator.{index}()`)
            lines.append(`    store {llvm_type} %drawn{index}, ptr %slot{index}`)
        lines.append(`    call void @sigil_property_argument(ptr @.sigil.property.{case_index}.{index}.name, ptr {shape}, ptr %slot{index})`)
        lines.append(`    %argument{index} = load {llvm_type}, ptr %slot{index}`)
        arguments.append(`{llvm_type} %argument{index}`)
    if signature.asynchronous:
        # The property runner invokes this callback once for each generated case.
        # Keep the arguments live until the root task and its children are done.
        declarations.set('sigil_task_run_main', 'declare i8 @sigil_task_run_main(ptr, ptr)')
        declarations.set('sigil_task_release', 'declare void @sigil_task_release(ptr)')
        declarations.set('sigil_task_exit_status', 'declare i32 @sigil_task_exit_status(i32)')
        lines.append(`    %task = call ptr {label}({', '.join(arguments)})`)
        lines.append('    %result = alloca ptr')
        lines.append('    %outcome = call i8 @sigil_task_run_main(ptr %task, ptr %result)')
        lines.append('    call void @sigil_task_release(ptr %task)')
        lines.append('    %status = zext i8 %outcome to i32')
        lines.append('    %exit = call i32 @sigil_task_exit_status(i32 %status)')
    else:
        lines.append(`    call void {label}({', '.join(arguments)})`)
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        if (layouts.reference_family(kind) != '' or property_shape(kind).number >= SHAPE_LIST or callable_kind(kind) or
            layouts.protocol_layout(kind) is LoweredProtocol or layouts.record_layout(kind) is LoweredRecord):
            lines.append(`    call void @{element_operations(kind)}.release(ptr %slot{index})`)
    if signature.asynchronous:
        lines.append('    %failed = icmp ne i32 %exit, 0')
        lines.append('    br i1 %failed, label %stop, label %complete')
        lines.append('stop:')
        lines.append('    call void @sigil_stop(i32 %exit)')
        lines.append('    unreachable')
        lines.append('complete:')
    lines.append('    ret void')
    lines.append('}')
    return Ok(lines)
