fn enum_constant(name: string, variant: string) -> string:
    return `@.sigil.enum.{encoding.hex(encoding.utf8(name))}.{encoding.hex(encoding.utf8(variant))}`

fn emit_enum_constants(layouts: LoweredTypes, sections: list[string]) -> None:
    for name, layout in layouts.enums:
        for index in 0..layout.variants.len():
            let variant = layout.variants.get(index)
            let fields = layouts.record_layout(layout.records.get(variant, ''))
            if fields is LoweredRecord and fields.fields.len() == 0:
                let label = enum_constant(name, variant)
                sections.append(`{label} = private constant \{ i64, ptr, i64 \} \{ i64 0, ptr null, i64 {index} \}`)

fn enum_runtime() -> list[string]:
    # The C equality routine expects two active payloads. Inactive sum payloads are zero.
    return ['declare void @sigil_enum_retain(ptr)', 'declare void @sigil_enum_release(ptr)',
            'declare i8 @sigil_enum_equals(ptr, ptr)',
            'define internal i1 @.sigil.enum.equals(ptr %left, ptr %right) {',
            'entry:', '    %same = icmp eq ptr %left, %right',
            '    br i1 %same, label %identical, label %check',
            'identical:', '    ret i1 true', 'check:',
            '    %missing.left = icmp eq ptr %left, null', '    %missing.right = icmp eq ptr %right, null',
            '    %missing = or i1 %missing.left, %missing.right',
            '    br i1 %missing, label %absent, label %values',
            'absent:', '    ret i1 false', 'values:',
            '    %equal = call i8 @sigil_enum_equals(ptr %left, ptr %right)',
            '    %result = icmp ne i8 %equal, 0', '    ret i1 %result', '}']
