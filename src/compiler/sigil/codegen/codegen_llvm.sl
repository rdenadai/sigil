from codegen_errors import CodegenError

extern 'C' fn LLVMGetVersion(major: ptr[int32], minor: ptr[int32], patch: ptr[int32]) -> None
extern 'C' fn LLVMContextCreate() -> ptr[byte]
extern 'C' fn LLVMContextDispose(context: ptr[byte]) -> None
extern 'C' fn LLVMCreateMemoryBufferWithMemoryRangeCopy(text: ptr[byte], size: int64, name: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMParseIRInContext(context: ptr[byte], memory: ptr[byte], module_ref: ptr[ptr[byte]], error: ptr[cstring]) -> int32
extern 'C' fn LLVMVerifyModule(module_ref: ptr[byte], action: int32, error: ptr[cstring]) -> int32
extern 'C' fn LLVMDisposeModule(module_ref: ptr[byte]) -> None
extern 'C' fn LLVMDisposeMessage(message: cstring) -> None
extern 'C' fn LLVMInitializeX86TargetInfo() -> None
extern 'C' fn LLVMInitializeX86Target() -> None
extern 'C' fn LLVMInitializeX86TargetMC() -> None
extern 'C' fn LLVMInitializeX86AsmPrinter() -> None
extern 'C' fn LLVMGetDefaultTargetTriple() -> cstring
extern 'C' fn LLVMGetTargetFromTriple(target: cstring, slot: ptr[ptr[byte]], error: ptr[cstring]) -> int32
extern 'C' fn LLVMCreateTargetMachine(target: ptr[byte], triple: cstring, cpu: ptr[byte], features: ptr[byte],
                                      optimization: int32, relocation: int32, model: int32) -> ptr[byte]
extern 'C' fn LLVMCreateTargetDataLayout(machine: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMSetModuleDataLayout(module_ref: ptr[byte], layout: ptr[byte]) -> None
extern 'C' fn LLVMDisposeTargetData(layout: ptr[byte]) -> None
extern 'C' fn LLVMSetTarget(module_ref: ptr[byte], triple: cstring) -> None
extern 'C' fn LLVMGetModuleContext(module_ref: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMGetFirstFunction(module_ref: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMGetNextFunction(target_function: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMIsDeclaration(target_function: ptr[byte]) -> int32
extern 'C' fn LLVMGetEnumAttributeKindForName(name: string, length: int64) -> int32
extern 'C' fn LLVMCreateEnumAttribute(context: ptr[byte], kind: int32, value: int64) -> ptr[byte]
extern 'C' fn LLVMAddAttributeAtIndex(target_function: ptr[byte], index: int32, attribute: ptr[byte]) -> None
extern 'C' fn LLVMCreatePassBuilderOptions() -> ptr[byte]
extern 'C' fn LLVMRunPasses(module_ref: ptr[byte], pipeline: ptr[byte], machine: ptr[byte], options: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMGetErrorMessage(error: ptr[byte]) -> cstring
extern 'C' fn LLVMDisposeErrorMessage(error: cstring) -> None
extern 'C' fn LLVMDisposePassBuilderOptions(options: ptr[byte]) -> None
extern 'C' fn LLVMTargetMachineEmitToFile(machine: ptr[byte], module_ref: ptr[byte], filename: string,
                                          kind: int32, error: ptr[cstring]) -> int32
extern 'C' fn LLVMPrintModuleToFile(module_ref: ptr[byte], filename: string, error: ptr[cstring]) -> int32
extern 'C' fn LLVMDisposeTargetMachine(machine: ptr[byte]) -> None
extern 'C' fn calloc(count: int64, size: int64) -> ptr[byte]
extern 'C' fn free(memory: ptr[byte]) -> None
extern 'C' fn snprintf(buffer: ptr[byte], size: int64, format: string, ...) -> int32

fn message(slot: ptr[cstring], operation: string) -> CodegenError:
    unsafe:
        let error = slot.read()
        if error.is_null():
            return CodegenError { message: operation }
        let text = string(error)
        LLVMDisposeMessage(error)
    return CodegenError { message: `{operation}: {text}` }

fn verify_ir(module_ref: ptr[byte], operation: string) -> Result[None, CodegenError]:
    unsafe:
        # LLVM can allocate an empty message even on success. Keep its output
        # separate from the slot reused for target lookup and object emission.
        let slot = ptr[cstring](calloc(1, 8))
        if slot.is_null():
            return Err(CodegenError { message: 'Native LLVM codegen ran out of memory' })
        if LLVMVerifyModule(module_ref, 2, slot) != 0:
            let problem = message(slot, operation)
            free(ptr[byte](slot))
            return Err(problem)
        let text = slot.read()
        if not text.is_null():
            LLVMDisposeMessage(text)
        free(ptr[byte](slot))
    return Ok(None)

fn apply_passes(module_ref: ptr[byte], machine: ptr[byte], scratch: ptr[byte], pipeline: string,
                operation: string) -> Result[None, CodegenError]:
    unsafe:
        let _ = snprintf(scratch, 16, '%s', pipeline)
        let options = LLVMCreatePassBuilderOptions()
        let status = LLVMRunPasses(module_ref, scratch, machine, options)
        LLVMDisposePassBuilderOptions(options)
        if not status.is_null():
            let reason = LLVMGetErrorMessage(status)
            let text = string(reason)
            LLVMDisposeErrorMessage(reason)
            return Err(CodegenError { message: `{operation} failed: {text}` })
    return Ok(None)

fn instrument_addresses(module_ref: ptr[byte], machine: ptr[byte], scratch: ptr[byte]) -> Result[None, CodegenError]:
    unsafe:
        let attribute_name = 'sanitize_address'
        let kind = LLVMGetEnumAttributeKindForName(attribute_name, attribute_name.len())
        if kind == 0:
            return Err(CodegenError { message: 'LLVM does not provide the sanitize_address function attribute' })
        let context = LLVMGetModuleContext(module_ref)
        let attribute = LLVMCreateEnumAttribute(context, kind, 0)
        let target_function = LLVMGetFirstFunction(module_ref)
        loop not target_function.is_null():
            if LLVMIsDeclaration(target_function) == 0:
                # LLVMAttributeFunctionIndex is the unsigned representation of -1.
                LLVMAddAttributeAtIndex(target_function, -1, attribute)
            target_function := LLVMGetNextFunction(target_function)
    return apply_passes(module_ref, machine, scratch, 'asan', 'LLVM AddressSanitizer')

export record IrFiles:
    initial: string = ''
    optimized: string = ''

fn save_ir(module_ref: ptr[byte], filename: string, error: ptr[cstring]) -> Result[None, CodegenError]:
    unsafe:
        if filename != '' and LLVMPrintModuleToFile(module_ref, filename, error) != 0:
            return Err(message(error, 'LLVM IR emission failed'))
    return Ok(None)

fn generate(module_ref: ptr[byte], machine: ptr[byte], scratch: ptr[byte], error: ptr[cstring],
            destination: string, optimized: bool, ir_files: IrFiles, sanitize: bool) -> Result[None, CodegenError]:
    try save_ir(module_ref, ir_files.initial, error)
    if optimized:
        try apply_passes(module_ref, machine, scratch, 'default<O3>', 'LLVM optimization')
    if sanitize:
        try instrument_addresses(module_ref, machine, scratch)
    try verify_ir(module_ref, 'LLVM verification after optimization failed')
    unsafe:
        try save_ir(module_ref, ir_files.optimized, error)
        if LLVMTargetMachineEmitToFile(machine, module_ref, destination, 1, error) != 0:
            return Err(message(error, 'LLVM object emission failed'))
    return Ok(None)

fn target_module(module_ref: ptr[byte], slot: ptr[ptr[byte]], error: ptr[cstring], scratch: ptr[byte],
                 destination: string, optimized: bool, ir_files: IrFiles, sanitize: bool) -> Result[None, CodegenError]:
    unsafe:
        LLVMInitializeX86TargetInfo()
        LLVMInitializeX86Target()
        LLVMInitializeX86TargetMC()
        LLVMInitializeX86AsmPrinter()
        let triple = LLVMGetDefaultTargetTriple()
        if LLVMGetTargetFromTriple(triple, slot, error) != 0:
            LLVMDisposeMessage(triple)
            return Err(message(error, 'LLVM target lookup failed'))
        scratch.write(byte(0))
        let machine = LLVMCreateTargetMachine(slot.read(), triple, scratch, scratch, 2, 2, 0)
        if machine.is_null():
            LLVMDisposeMessage(triple)
            return Err(CodegenError { message: 'LLVM could not create a target machine' })
        LLVMSetTarget(module_ref, triple)
        LLVMDisposeMessage(triple)
        let layout = LLVMCreateTargetDataLayout(machine)
        LLVMSetModuleDataLayout(module_ref, layout)
        LLVMDisposeTargetData(layout)
        let result = generate(module_ref, machine, scratch, error, destination, optimized, ir_files, sanitize)
        LLVMDisposeTargetMachine(machine)
    return result

fn lower_module(context: ptr[byte], ir: string, text: ptr[byte], scratch: ptr[byte], slot: ptr[ptr[byte]],
                error: ptr[cstring], destination: string, optimized: bool, ir_files: IrFiles, sanitize: bool) -> Result[None, CodegenError]:
    unsafe:
        let count = snprintf(text, ir.len() + 1, '%s', ir)
        if int64(count) != ir.len():
            return Err(CodegenError { message: 'Native LLVM lowering expected ASCII IR' })
        let _ = snprintf(scratch, 16, '%s', 'sigil')
        let buffer = LLVMCreateMemoryBufferWithMemoryRangeCopy(text, int64(count), scratch)
        if LLVMParseIRInContext(context, buffer, slot, error) != 0:
            return Err(message(error, 'LLVM could not read generated IR'))
        let module_ref = slot.read()
        let result = match verify_ir(module_ref, 'Generated LLVM IR failed verification'):
            Ok(_) => target_module(module_ref, slot, error, scratch, destination, optimized, ir_files, sanitize)
            Err(problem) => Err(problem)
        LLVMDisposeModule(module_ref)
    return result

export fn llvm_object(ir: string, destination: string, optimized: bool = true,
                      ir_files: IrFiles = IrFiles {}, sanitize: bool = false) -> Result[None, CodegenError]:
    if destination == '' or destination.contains('\0'):
        return Err(CodegenError { message: 'Native codegen needs a valid object filename' })
    unsafe:
        let context = LLVMContextCreate()
        let text = calloc(ir.len() + 1, 1)
        let scratch = calloc(16, 1)
        # This first target is x86-64. Each output slot stores one native pointer.
        let slot = ptr[ptr[byte]](calloc(1, 8))
        let error = ptr[cstring](calloc(1, 8))
        let result = (text.is_null() or scratch.is_null() or slot.is_null() or error.is_null() ?
            Err(CodegenError { message: 'Native LLVM codegen ran out of memory' }) :
            lower_module(context, ir, text, scratch, slot, error, destination, optimized, ir_files, sanitize))
        free(ptr[byte](error))
        free(ptr[byte](slot))
        free(scratch)
        free(text)
        LLVMContextDispose(context)
    return result

# The version of the LLVM library that this compiler loaded.
export fn llvm_library_version() -> string:
    unsafe:
        let major = ptr[int32](calloc(1, 4))
        let minor = ptr[int32](calloc(1, 4))
        let patch = ptr[int32](calloc(1, 4))
        if major.is_null() or minor.is_null() or patch.is_null():
            return 'unknown'
        LLVMGetVersion(major, minor, patch)
        let version = `{major.read()}.{minor.read()}.{patch.read()}`
        free(ptr[byte](patch))
        free(ptr[byte](minor))
        free(ptr[byte](major))
        return version

export fn llvm_cache_target() -> string:
    unsafe:
        let triple = LLVMGetDefaultTargetTriple()
        if triple.is_null():
            return ''
        let target = string(triple)
        LLVMDisposeMessage(triple)
        return target
