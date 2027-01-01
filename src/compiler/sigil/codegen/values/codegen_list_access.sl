from analyzer_scalars import refinement_storage
from codegen_types import element_storage_type, floating, scalar

export fn list_access_name(kind: string, operation: string) -> string:
    return scalar(kind) and refinement_storage(kind) != 'string' ? `.sigil.list.{operation}.{element_storage_type(kind)}` : `sigil_list_{operation}`

fn plain_accessor(kind: string, writing: bool) -> list[string]:
    let ty = element_storage_type(kind)
    let operation = writing ? 'set' : 'get'
    let lines = [`define internal i8 @.sigil.list.{operation}.{ty}(ptr %list, i64 %index, ptr %slot) alwaysinline \{`,
                 'entry:',
                 '    %missing = icmp eq ptr %list, null',
                 '    br i1 %missing, label %invalid, label %bounds',
                 'bounds:',
                 '    %length.slot = getelementptr inbounds %sigil.list, ptr %list, i32 0, i32 1',
                 '    %length = load i64, ptr %length.slot',
                 '    %accepted = icmp ult i64 %index, %length']
    if writing:
        let checks = ['    %frozen.slot = getelementptr inbounds %sigil.list, ptr %list, i32 0, i32 4',
                      '    %held.slot = getelementptr inbounds %sigil.list, ptr %list, i32 0, i32 5',
                      '    %frozen = load i8, ptr %frozen.slot', '    %held = load i32, ptr %held.slot',
                      '    %mutable = icmp eq i8 %frozen, 0', '    %available = icmp eq i32 %held, 0',
                      '    %writable = and i1 %mutable, %available',
                      '    %permitted = and i1 %accepted, %writable',
                      '    br i1 %permitted, label %access, label %runtime',
                      'runtime:',
                      '    %result = call i8 @sigil_list_set(ptr %list, i64 %index, ptr %slot)',
                      '    ret i8 %result']
        for check in checks:
            lines.append(check)
    else:
        lines.append('    br i1 %accepted, label %access, label %invalid')
    let element = ['invalid:', '    ret i8 0', 'access:',
                   '    %data.slot = getelementptr inbounds %sigil.list, ptr %list, i32 0, i32 7',
                   '    %data = load ptr, ptr %data.slot',
                   `    %item = getelementptr inbounds {ty}, ptr %data, i64 %index`]
    for instruction in element:
        lines.append(instruction)
    if writing:
        let comparison = floating(kind) ? 'fcmp une' : 'icmp ne'
        let write = [`    %previous = load {ty}, ptr %item`, `    %new = load {ty}, ptr %slot`,
                     `    store {ty} %new, ptr %item`, `    %changed = {comparison} {ty} %previous, %new`,
                     '    %delta = zext i1 %changed to i64',
                     '    %version.slot = getelementptr inbounds %sigil.list, ptr %list, i32 0, i32 3',
                     '    %version = load i64, ptr %version.slot',
                     '    %next = add i64 %version, %delta', '    store i64 %next, ptr %version.slot']
        for instruction in write:
            lines.append(instruction)
    else:
        lines.append(`    %value = load {ty}, ptr %item`)
        lines.append(`    store {ty} %value, ptr %slot`)
    lines.append('    ret i8 1')
    lines.append('}')
    return lines

export fn list_access_ir() -> list[string]:
    # The layout matches struct sigil_list in src/runtime/lists_internal.h.
    let lines = ['%sigil.list = type { i64, i64, i64, i64, i8, i32, %sigil.type_ops, ptr }',
                 'define internal i64 @.sigil.list.len(ptr %list) alwaysinline {',
                 'entry:', '    %missing = icmp eq ptr %list, null',
                 '    br i1 %missing, label %empty, label %present',
                 'empty:', '    ret i64 0',
                 'present:',
                 '    %length.slot = getelementptr inbounds %sigil.list, ptr %list, i32 0, i32 1',
                 '    %length = load i64, ptr %length.slot', '    ret i64 %length', '}']
    for kind in ['byte', 'int32', 'int64', 'float32', 'float64']:
        for writing in [false, true]:
            for instruction in plain_accessor(kind, writing):
                lines.append(instruction)
    return lines
