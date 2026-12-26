fn hashed_runtime() -> list[string]:
    let declarations = ['declare i64 @sigil_string_hash(ptr)', 'declare i64 @sigil_enum_hash(ptr)',
                        'declare i64 @sigil_hash_field(i64, i64)',
                        'declare i8 @sigil_hash_leave()', 'declare void @sigil_hash_return(i8)',
                        'declare ptr @sigil_map_new(ptr, ptr, ptr, ptr, i64)',
                        'declare ptr @sigil_set_new(ptr, ptr, i64)',
                        'declare i8 @sigil_map_entry_at(ptr, i64, ptr, ptr)',
                        'declare i8 @sigil_map_get(ptr, ptr, ptr)', 'declare i8 @sigil_map_set(ptr, ptr, ptr)',
                        'declare i8 @sigil_map_take(ptr, ptr, ptr)', 'declare i8 @sigil_map_value_contains(ptr, ptr)',
                        'declare ptr @sigil_map_keys(ptr)', 'declare ptr @sigil_map_values(ptr)',
                        'declare i8 @sigil_set_get(ptr, i64, ptr)',
                        'declare i8 @sigil_set_add(ptr, ptr)', 'declare i8 @sigil_set_discard(ptr, ptr)']
    for family in ['list', 'array', 'map', 'set']:
        declarations.append(`declare i64 @sigil_{family}_hash(ptr)`)
    for family in ['map', 'set']:
        declarations.append(`declare ptr @sigil_{family}_copy_frozen(ptr)`)
        declarations.append(`declare void @sigil_{family}_retain(ptr)`)
        declarations.append(`declare void @sigil_{family}_release(ptr)`)
        declarations.append(`declare i64 @sigil_{family}_len(ptr)`)
        declarations.append(`declare i8 @sigil_{family}_equals(ptr, ptr)`)
        declarations.append(`declare i8 @sigil_{family}_contains(ptr, ptr)`)
        declarations.append(`declare i8 @sigil_{family}_clear(ptr)`)
    return declarations
