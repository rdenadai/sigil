from analyzer_symbols import Signature
from codegen_errors import CodegenError
from codegen_property_cases import property_type_supported
from source_unit import CompileUnit

export fn find_test_cases(unit: CompileUnit, names: list[string]) -> Result[list[Signature], CodegenError]:
    let available: map[string, Signature] = {}
    for signature in unit.analysis.signatures:
        if unit.analysis.tests.get(signature.name) is not None:
            available.set(signature.name, signature)
    let cases: list[Signature] = []
    for name in names:
        let signature = available.get(`test '{name}'`)
        if signature is not Signature:
            return Err(CodegenError { message: `No native test named '{name}'` })
        for index in 0..signature.parameter_types.len():
            let kind = signature.parameter_types.get(index)
            if signature.test_generators.get(index) is None and not property_type_supported(kind):
                return Err(CodegenError { message: `Native property test '{name}' has no generator for '{kind}' yet` })
        cases.append(signature)
    return Ok(cases)

export fn test_case_name(index: int64) -> string:
    return `@.sigil.test.{index}`

export fn test_dispatch(cases: list[Signature], initialize_environment: bool, initializers: list[string],
                        native_declarations: map[string, string], sites: int64 = -1) -> list[string]:
    native_declarations.set('strtol', 'declare i64 @strtol(ptr, ptr, i32)')
    native_declarations.set('sigil_test_finish', 'declare void @sigil_test_finish()')
    let lines = [
        'define i32 @main(i32 %argc, ptr %argv) {',
        'entry:',
        '    %has_case = icmp sge i32 %argc, 2',
        '    br i1 %has_case, label %argument, label %invalid',
        'argument:',
        '    %argument_slot = getelementptr ptr, ptr %argv, i64 1',
        '    %argument_text = load ptr, ptr %argument_slot',
        '    %argument_end = alloca ptr',
        '    %case_number = call i64 @strtol(ptr %argument_text, ptr %argument_end, i32 10)',
        '    %end_pointer = load ptr, ptr %argument_end',
        '    %consumed = icmp ne ptr %end_pointer, %argument_text',
        '    %end_byte = load i8, ptr %end_pointer',
        '    %fully_consumed = icmp eq i8 %end_byte, 0',
        '    %valid_number = and i1 %consumed, %fully_consumed',
        '    br i1 %valid_number, label %prepare, label %invalid',
        'prepare:',
        '    call void @sigil_stack_watch()',
    ]
    if sites >= 0:
        native_declarations.set('sigil_coverage_open', 'declare void @sigil_coverage_open(i64)')
        lines.append(`    call void @sigil_coverage_open(i64 {sites})`)
    if initialize_environment:
        lines.append('    call void @sigil_env_start(i32 1, ptr %argv)')
    for initializer in initializers:
        lines.append(`    call void {initializer}()`)
    # A failed assertion of an async test cancels its Tasks and runs their cleanups.
    for entry in cases:
        if entry.asynchronous:
            native_declarations.set('sigil_test_scope_watch_tasks', 'declare void @sigil_test_scope_watch_tasks(ptr)')
            native_declarations.set('sigil_test_tasks_drain', 'declare void @sigil_test_tasks_drain(ptr)')
            lines.append('    call void @sigil_test_scope_watch_tasks(ptr @sigil_test_tasks_drain)')
            break
    lines.append('    switch i64 %case_number, label %invalid [')
    for index in 0..cases.len():
        lines.append(`        i64 {index}, label %case{index}`)
    lines.append('    ]')
    for index in 0..cases.len():
        lines.append(`case{index}:`)
        let label = test_case_name(index)
        if cases.get(index).parameters.len() != 0:
            native_declarations.set('sigil_property_run', 'declare i32 @sigil_property_run(i32, ptr, ptr)')
            lines.append(`    %property{index} = call i32 @sigil_property_run(i32 %argc, ptr %argv, ptr {label}.case)`)
            lines.append(`    ret i32 %property{index}`)
        else if cases.get(index).asynchronous:
            native_declarations.set('sigil_task_run_main', 'declare i8 @sigil_task_run_main(ptr, ptr)')
            native_declarations.set('sigil_task_release', 'declare void @sigil_task_release(ptr)')
            native_declarations.set('sigil_task_exit_status', 'declare i32 @sigil_task_exit_status(i32)')
            lines.append(`    %task{index} = call ptr {label}()`)
            lines.append(`    %slot{index} = alloca ptr`)
            lines.append(`    %outcome{index} = call i8 @sigil_task_run_main(ptr %task{index}, ptr %slot{index})`)
            lines.append(`    call void @sigil_task_release(ptr %task{index})`)
            lines.append(`    %cancelled{index} = icmp ne i8 %outcome{index}, 0`)
            lines.append(`    %status{index} = zext i1 %cancelled{index} to i32`)
            lines.append(`    %exit{index} = call i32 @sigil_task_exit_status(i32 %status{index})`)
            lines.append('    call void @sigil_test_finish()')
            lines.append(`    ret i32 %exit{index}`)
        else:
            lines.append(`    call void {label}()`)
            lines.append('    call void @sigil_test_finish()')
            lines.append('    ret i32 0')
    lines.append('invalid:')
    lines.append('    ret i32 2')
    lines.append('}')
    return lines
