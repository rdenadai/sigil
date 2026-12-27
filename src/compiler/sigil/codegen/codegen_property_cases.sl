from analyzer_scalars import integer_literal
from analyzer_symbols import Signature
from codegen_types import LoweredTypes, array_parts, element_operations, list_element, map_parts, set_element, sum_parts, tuple_parts, union_parts, variadic_tuple_element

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
const SHAPE_NATIVE_UNION: int64 = 22

record PropertyShape:
    number: int64
    parts: list[string] = []
    length: int64 = 0

fn property_shape(kind: string) -> PropertyShape:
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
    for part in shape.parts:
        if (part == 'none' and shape.number >= SHAPE_LIST and shape.number <= SHAPE_VARIADIC_TUPLE) or not property_type_supported(part, depth + 1):
            return false
    return true

fn add_shape(lines: list[string], names: map[string, string], prefix: string, kind: string,
             layouts: LoweredTypes, elements: set[string]) -> string:
    let shape_kind = property_shape(kind)
    let shape = `@{prefix}.shape`
    let ops = kind == 'none' ? 'null' : `@{element_operations(kind)}`
    if kind != 'none':
        elements.add(kind)
    names.set(`{prefix}.type`, kind == 'none' ? 'None' : kind)
    let parts: list[string] = []
    let offsets: list[string] = []
    for index in 0..shape_kind.parts.len():
        let part = shape_kind.parts.get(index)
        let child = add_shape(lines, names, `{prefix}.part{index}`, part, layouts, elements)
        parts.append(`ptr {child}`)
        if shape_kind.number in [SHAPE_TUPLE, SHAPE_OPTION, SHAPE_RESULT, SHAPE_NATIVE_UNION]:
            let field = index + (shape_kind.number == SHAPE_TUPLE ? 0 : 1)
            let ty = layouts.llvm_type(kind)
            offsets.append(`i64 ptrtoint (ptr getelementptr ({ty}, ptr null, i32 0, i32 {field}) to i64)`)
    let children = parts.len() == 0 ? 'null' : `@{prefix}.parts`
    let positions = offsets.len() == 0 ? 'null' : `@{prefix}.offsets`
    if parts.len() > 0:
        lines.append(`{children} = private constant [{parts.len()} x ptr] [{', '.join(parts)}]`)
    if offsets.len() > 0:
        lines.append(`{positions} = private constant [{offsets.len()} x i64] [{', '.join(offsets)}]`)
    let layout = '{ i64, ptr, ptr, i64, i64, ptr, ptr, ptr, ptr }'
    lines.append(`{shape} = private constant {layout} \{ i64 {shape_kind.number}, ptr {ops}, ptr @{prefix}.type, i64 {shape_kind.length}, i64 {parts.len()}, ptr {children}, ptr {positions}, ptr null, ptr null \}`)
    return shape

export fn property_wrapper(label: string, case_index: int64, signature: Signature,
                           layouts: LoweredTypes, constants: map[string, string],
                           declarations: map[string, string], elements: set[string]) -> list[string]:
    declarations.set('sigil_property_generate', 'declare void @sigil_property_generate(ptr, ptr)')
    declarations.set('sigil_property_argument', 'declare void @sigil_property_argument(ptr, ptr, ptr)')
    let lines: list[string] = []
    let shapes: list[string] = []
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        let parameter = signature.parameters.get(index).value
        let prefix = `.sigil.property.{case_index}.{index}`
        constants.set(`{prefix}.name`, parameter)
        shapes.append(add_shape(lines, constants, prefix, kind, layouts, elements))
    lines.append(`define internal void {label}.case() \{`)
    lines.append('entry:')
    let arguments: list[string] = []
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        let llvm_type = layouts.payload_type(kind)
        let shape = shapes.get(index)
        lines.append(`    %slot{index} = alloca {llvm_type}`)
        lines.append(`    store {llvm_type} zeroinitializer, ptr %slot{index}`)
        lines.append(`    call void @sigil_property_generate(ptr {shape}, ptr %slot{index})`)
        lines.append(`    call void @sigil_property_argument(ptr @.sigil.property.{case_index}.{index}.name, ptr {shape}, ptr %slot{index})`)
        lines.append(`    %argument{index} = load {llvm_type}, ptr %slot{index}`)
        arguments.append(`{llvm_type} %argument{index}`)
    lines.append(`    call void {label}({', '.join(arguments)})`)
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        if kind == 'string' or property_shape(kind).number >= SHAPE_LIST:
            lines.append(`    call void @{element_operations(kind)}.release(ptr %slot{index})`)
    lines.append('    ret void')
    lines.append('}')
    return lines
