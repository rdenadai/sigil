fn protocol_runtime() -> list[string]:
    return ['declare void @sigil_protocol_retain(ptr, ptr)',
            'declare void @sigil_protocol_release(ptr, ptr)',
            'declare ptr @sigil_enum_new(ptr, i64, ptr)',
            'declare void @sigil_enum_destroy(ptr)',
            'declare void @sigil_error_report(ptr)',
            'declare void @sigil_pipeline_error_report(ptr, ptr)',
            'declare void @sigil_std_error_report(ptr, ptr, ptr, ptr)',
            'declare void @llvm.trap()',
            'define internal ptr @.sigil.protocol.require_self({ ptr, ptr } %argument, ptr %expected) {',
            'entry:',
            '    %actual = extractvalue { ptr, ptr } %argument, 1',
            '    %same = icmp eq ptr %actual, %expected',
            '    br i1 %same, label %matched, label %mismatch',
            'mismatch:',
            '    call void @sigil_trap_report(ptr @.protocol_self_mismatch, ptr null, i64 0)',
            '    call void @llvm.trap()',
            '    unreachable',
            'matched:',
            '    %data = extractvalue { ptr, ptr } %argument, 0',
            '    ret ptr %data',
            '}',
            'define internal ptr @.sigil.protocol.share_box(ptr %data, i1 %freeze) {',
            'entry:',
            '    call void @sigil_protocol_retain(ptr %data, ptr null)',
            '    ret ptr %data',
            '}',
            'define internal { ptr, ptr } @.sigil.protocol.snapshot({ ptr, ptr } %value, i1 %freeze) {',
            'entry:',
            '    %witness = extractvalue { ptr, ptr } %value, 1',
            '    %missing = icmp eq ptr %witness, null',
            '    br i1 %missing, label %absent, label %copy',
            'absent:',
            '    ret { ptr, ptr } zeroinitializer',
            'copy:',
            '    %slot = getelementptr ptr, ptr %witness, i64 1',
            '    %snapshot = load ptr, ptr %slot',
            '    %source = extractvalue { ptr, ptr } %value, 0',
            '    %data = call ptr %snapshot(ptr %source, i1 %freeze)',
            '    %result = insertvalue { ptr, ptr } %value, ptr %data, 0',
            '    ret { ptr, ptr } %result',
            '}',
            'define internal i1 @.sigil.protocol.equals({ ptr, ptr } %left, { ptr, ptr } %right) {',
            'entry:',
            '    %l = extractvalue { ptr, ptr } %left, 1',
            '    %r = extractvalue { ptr, ptr } %right, 1',
            '    %missing.l = icmp eq ptr %l, null',
            '    %missing.r = icmp eq ptr %r, null',
            '    %missing = or i1 %missing.l, %missing.r',
            '    br i1 %missing, label %absent, label %type',
            'absent:',
            '    %same.missing = and i1 %missing.l, %missing.r',
            '    ret i1 %same.missing',
            'type:',
            `    %type.slot.l = getelementptr ptr, ptr %l, i64 {PROTOCOL_EQUALITY_TAG_SLOT}`,
            `    %type.slot.r = getelementptr ptr, ptr %r, i64 {PROTOCOL_EQUALITY_TAG_SLOT}`,
            '    %type.l = load ptr, ptr %type.slot.l',
            '    %type.r = load ptr, ptr %type.slot.r',
            '    %same.type = icmp eq ptr %type.l, %type.r',
            '    br i1 %same.type, label %compare, label %different',
            'different:',
            '    ret i1 false',
            'compare:',
            '    %data.l = extractvalue { ptr, ptr } %left, 0',
            '    %data.r = extractvalue { ptr, ptr } %right, 0',
            '    %slot = getelementptr ptr, ptr %l, i64 2',
            '    %equals = load ptr, ptr %slot',
            '    %result = call i1 %equals(ptr %data.l, ptr %data.r)',
            '    ret i1 %result',
            '}',
            'define internal i64 @.sigil.protocol.hash({ ptr, ptr } %value) {',
            'entry:',
            '    %witness = extractvalue { ptr, ptr } %value, 1',
            '    %missing = icmp eq ptr %witness, null',
            '    br i1 %missing, label %zero, label %lookup',
            'lookup:',
            `    %slot = getelementptr ptr, ptr %witness, i64 {PROTOCOL_HASH_SLOT}`,
            '    %hasher = load ptr, ptr %slot',
            '    %unhashable = icmp eq ptr %hasher, null',
            '    br i1 %unhashable, label %zero, label %hash',
            'zero:',
            '    ret i64 0',
            'hash:',
            '    %data = extractvalue { ptr, ptr } %value, 0',
            '    %result = call i64 %hasher(ptr %data)',
            '    ret i64 %result',
            '}']

fn std_error_prefix(kind: string) -> string:
    return match kind:
        'sigil_module_3_std_5_files_2_io___IoError' => 'io'
        'sigil_module_3_std_7_network_3_net___NetError' => 'net'
        'sigil_module_3_std_6_system_7_process___ProcessError' => 'process'
        'sigil_module_3_std_6_system_6_shared___SharedError' => 'shared'
        'sigil_module_3_std_10_concurrent_6_worker___WorkerError' => 'worker'
        'sigil_module_3_std_7_numbers_6_matrix___MatrixError' => 'matrix'
        'sigil_module_3_std_7_numbers_6_random___RandomError' => 'random'
        _ => ''

fn supported_main_result(kind: string) -> bool:
    if kind in ['none', 'int32']:
        return true
    let parts = sum_parts(kind)
    if parts.len() != 2 or parts.get(0) != 'none':
        return false
    let error = parts.get(1)
    return error in [ERROR_PROTOCOL, PIPELINE_ERROR_KIND] or std_error_prefix(error) != ''
