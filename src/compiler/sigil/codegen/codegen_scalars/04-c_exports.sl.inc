export fn c_exports(units: list[CompileUnit]) -> list[Signature]:
    let exports: list[Signature] = []
    for unit in units:
        for signature in unit.analysis.signatures:
            if signature.c_export_name != '':
                exports.append(signature)
    return exports

fn internalize_library(sections: list[string]) -> None:
    for index in 0..sections.len():
        let line = sections.get(index)
        if line.starts_with('define ') and not line.starts_with('define internal ') and not line.starts_with('define private '):
            sections.set(index, ''.join(['define internal ', line.slice(7, line.len())]))

fn emit_export_initializer(sections: list[string], initializers: list[string],
                           declarations: map[string, string], per_thread: bool) -> Result[None, CodegenError]:
    if per_thread:
        emit_thread_initializer(sections, initializers)
        return Ok(None)
    let yield_declaration = 'declare i32 @sched_yield()'
    if declarations.get('sched_yield', yield_declaration) != yield_declaration:
        return Err(CodegenError { message: 'C declaration of sched_yield conflicts with the library initializer' })
    declarations.set('sched_yield', yield_declaration)
    # State 0 is new, 1 is running, and 2 is ready. An export reached again by
    # the initializing thread must observe only the modules initialized so far.
    for line in ['@.sigil.ffi.state = internal global i8 0',
                 '@.sigil.ffi.entered = internal thread_local global i1 false',
                 ''.join(['define internal void ', EXPORT_INIT, '() {']),
                 'entry:',
                 '    %entered = load i1, ptr @.sigil.ffi.entered',
                 '    br i1 %entered, label %done, label %check',
                 'check:',
                 '    %known = load atomic i8, ptr @.sigil.ffi.state acquire, align 1',
                 '    %ready = icmp eq i8 %known, 2',
                 '    br i1 %ready, label %done, label %claim',
                 'claim:',
                 '    %swapped = cmpxchg ptr @.sigil.ffi.state, i8 0, i8 1 acq_rel acquire',
                 '    %owner = extractvalue { i8, i1 } %swapped, 1',
                 '    br i1 %owner, label %initialize, label %wait',
                 'wait:',
                 '    %state = load atomic i8, ptr @.sigil.ffi.state acquire, align 1',
                 '    %finished = icmp eq i8 %state, 2',
                 '    br i1 %finished, label %done, label %yield',
                 'yield:',
                 '    call i32 @sched_yield()',
                 '    br label %wait',
                 'initialize:',
                 '    store i1 true, ptr @.sigil.ffi.entered']:
        sections.append(line)
    for initializer in initializers:
        sections.append(`    call void {initializer}()`)
    for line in ['    store atomic i8 2, ptr @.sigil.ffi.state release, align 1',
                 '    store i1 false, ptr @.sigil.ffi.entered', '    br label %done', 'done:', '    ret void', '}']:
        sections.append(line)
    return Ok(None)

# Each thread of a C program that calls a library with workers has its own variables, and initializes them.
fn emit_thread_initializer(sections: list[string], initializers: list[string]) -> None:
    for line in ['@.sigil.ffi.done = internal thread_local global i1 false',
                 ''.join(['define internal void ', EXPORT_INIT, '() {']),
                 'entry:',
                 '    %done = load i1, ptr @.sigil.ffi.done',
                 '    br i1 %done, label %finished, label %run',
                 'run:',
                 '    store i1 true, ptr @.sigil.ffi.done']:
        sections.append(line)
    for initializer in initializers:
        sections.append(`    call void {initializer}()`)
    for line in ['    br label %finished', 'finished:', '    ret void', '}']:
        sections.append(line)

fn emit_c_export(sections: list[string], signature: Signature, layouts: LoweredTypes) -> None:
    let parameters: list[string] = []
    let arguments: list[string] = []
    for index in 0..signature.parameter_types.len():
        let kind = signature.parameter_types.get(index)
        let value = `%p{index}`
        parameters.append(`{c_parameter_type(kind)} {value}`)
        arguments.append(`{layouts.llvm_type(kind)} {value}`)
    let result = layouts.llvm_type(signature.return_type)
    let destination = symbol(signature.module_name, signature.name)
    let header = `define {c_return_type(signature.return_type)} @{signature.c_export_name}({', '.join(parameters)})`
    sections.append(''.join([header, ' {']))
    sections.append('entry:')
    sections.append(`    call void {EXPORT_INIT}()`)
    let call = `call {result} {destination}({', '.join(arguments)})`
    if signature.return_type == 'none':
        sections.append(`    {call}`)
        sections.append('    ret void')
    else:
        sections.append(`    %result = {call}`)
        sections.append(`    ret {result} %result`)
    sections.append('}')
