from analyzer_symbols import Signature
from codegen_types import LoweredTypes

# These numbers and the shape layout are shared with src/runtime/testing/property.h.
const SCALARS = ['none', 'bool', 'byte', 'char', 'int8', 'int32', 'int64', 'float32', 'float64', 'string']

export fn scalar_shape(kind: string) -> int64:
    let index: int64 = 0
    for candidate in SCALARS:
        index += 1
        if kind == candidate:
            return index
    return 0

fn add_scalar_argument(lines: list[string], names: map[string, string], case_index: int64, index: int64,
                       parameter: string, kind: string) -> string:
    let prefix = `.sigil.property.{case_index}.{index}`
    let shape = `@{prefix}.shape`
    names.set(`{prefix}.type`, kind)
    names.set(`{prefix}.name`, parameter)
    let number = scalar_shape(kind)
    let layout = '{ i64, ptr, ptr, i64, i64, ptr, ptr, ptr, ptr }'
    lines.append(`{shape} = private constant {layout} \{ i64 {number}, ptr null, ptr @{prefix}.type, i64 0, i64 0, ptr null, ptr null, ptr null, ptr null \}`)
    return shape

export fn property_wrapper(label: string, case_index: int64, signature: Signature,
                           layouts: LoweredTypes, constants: map[string, string],
                           declarations: map[string, string]) -> list[string]:
    declarations.set('sigil_property_generate', 'declare void @sigil_property_generate(ptr, ptr)')
    declarations.set('sigil_property_argument', 'declare void @sigil_property_argument(ptr, ptr, ptr)')
    let lines: list[string] = []
    let shapes: list[string] = []
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        let parameter = signature.parameters.get(index).value
        shapes.append(add_scalar_argument(lines, constants, case_index, index, parameter, kind))
    lines.append(`define internal void {label}.case() \{`)
    lines.append('entry:')
    let arguments: list[string] = []
    for index in 0..signature.parameters.len():
        let kind = signature.parameter_types.get(index)
        let llvm_type = layouts.payload_type(kind)
        let shape = shapes.get(index)
        lines.append(`    %slot{index} = alloca [2 x i64], align 8`)
        lines.append(`    store [2 x i64] zeroinitializer, ptr %slot{index}, align 8`)
        lines.append(`    call void @sigil_property_generate(ptr {shape}, ptr %slot{index})`)
        lines.append(`    call void @sigil_property_argument(ptr @.sigil.property.{case_index}.{index}.name, ptr {shape}, ptr %slot{index})`)
        lines.append(`    %argument{index} = load {llvm_type}, ptr %slot{index}`)
        arguments.append(`{llvm_type} %argument{index}`)
    lines.append(`    call void {label}({', '.join(arguments)})`)
    for index in 0..signature.parameters.len():
        if signature.parameter_types.get(index) == 'string':
            lines.append(`    call void @sigil_string_release(ptr %argument{index})`)
    lines.append('    ret void')
    lines.append('}')
    return lines
