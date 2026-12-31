from codegen_errors import CodegenError
from target_platform import family_of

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
extern 'C' fn LLVMInitializeAArch64TargetInfo() -> None
extern 'C' fn LLVMInitializeAArch64Target() -> None
extern 'C' fn LLVMInitializeAArch64TargetMC() -> None
extern 'C' fn LLVMInitializeAArch64AsmPrinter() -> None
extern 'C' fn dlopen(filename: ptr[byte], flags: int32) -> ptr[byte]
extern 'C' fn dlsym(owner: ptr[byte], symbol: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMGetDefaultTargetTriple() -> cstring
extern 'C' fn LLVMGetTargetFromTriple(target: ptr[byte], slot: ptr[ptr[byte]], error: ptr[cstring]) -> int32
extern 'C' fn LLVMCreateTargetMachine(target: ptr[byte], triple: ptr[byte], cpu: ptr[byte], features: ptr[byte],
                                      optimization: int32, relocation: int32, model: int32) -> ptr[byte]
extern 'C' fn LLVMCreateTargetDataLayout(machine: ptr[byte]) -> ptr[byte]
extern 'C' fn LLVMSetModuleDataLayout(module_ref: ptr[byte], layout: ptr[byte]) -> None
extern 'C' fn LLVMDisposeTargetData(layout: ptr[byte]) -> None
extern 'C' fn LLVMSetTarget(module_ref: ptr[byte], triple: ptr[byte]) -> None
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

# The compiler can build for a target other than the machine that runs it. LLVM keeps
# one backend per family of processors, and the family of the triple says which one to
# register. Some builds of the library carry only the family of their own machine, so the
# compiler asks the loader before it calls a backend that the library may not carry.
fn library_has(name: string) -> bool:
    unsafe:
        let library = dlopen(ptr[byte](), 1)
        if library.is_null():
            return false
        let size = name.len() + 1
        let buffer = calloc(size, 1)
        if buffer.is_null():
            return false
        let count = snprintf(buffer, size, '%s', name)
        let symbol = dlsym(library, buffer)
        let found = int64(count) == name.len() and not symbol.is_null()
        free(buffer)
        return found

# One branch per family of processors. LLVM names each family apart, and a
# family the library does not carry cannot be built for.
fn register_target(triple: string) -> Result[None, CodegenError]:
    let family = family_of(triple)
    if family == 'x86_64':
        unsafe:
            LLVMInitializeX86TargetInfo()
            LLVMInitializeX86Target()
            LLVMInitializeX86TargetMC()
            LLVMInitializeX86AsmPrinter()
        return Ok(None)
    if family == 'aarch64':
        # Some builds of the library carry only the family of their own machine.
        if not library_has('LLVMInitializeAArch64TargetInfo'):
            return Err(CodegenError { message: 'This compiler carries no AArch64 backend; build it against an LLVM that has one' })
        unsafe:
            LLVMInitializeAArch64TargetInfo()
            LLVMInitializeAArch64Target()
            LLVMInitializeAArch64TargetMC()
            LLVMInitializeAArch64AsmPrinter()
        return Ok(None)
    return Err(CodegenError { message: `LLVM has no target for '{triple}'` })

fn target_module(module_ref: ptr[byte], slot: ptr[ptr[byte]], error: ptr[cstring], scratch: ptr[byte],
                 destination: string, optimized: bool, ir_files: IrFiles, sanitize: bool,
                 triple: string) -> Result[None, CodegenError]:
    unsafe:
        let name = triple
        if name == '':
            let own = LLVMGetDefaultTargetTriple()
            if own.is_null():
                return Err(CodegenError { message: 'LLVM has no default target triple' })
            name := string(own)
            LLVMDisposeMessage(own)
        try register_target(name)
        # The C library keeps the triple while it works, so the buffer belongs to C.
        let size = name.len() + 1
        let buffer = calloc(size, 1)
        if buffer.is_null():
            return Err(CodegenError { message: 'Native LLVM codegen ran out of memory' })
        let count = snprintf(buffer, size, '%s', name)
        if int64(count) != name.len():
            free(buffer)
            return Err(CodegenError { message: 'Native LLVM codegen could not copy the target triple' })
        if LLVMGetTargetFromTriple(buffer, slot, error) != 0:
            free(buffer)
            return Err(message(error, 'LLVM target lookup failed'))
        scratch.write(byte(0))
        let machine = LLVMCreateTargetMachine(slot.read(), buffer, scratch, scratch, 2, 2, 0)
        if machine.is_null():
            free(buffer)
            return Err(CodegenError { message: 'LLVM could not create a target machine' })
        LLVMSetTarget(module_ref, buffer)
        free(buffer)
        let layout = LLVMCreateTargetDataLayout(machine)
        LLVMSetModuleDataLayout(module_ref, layout)
        LLVMDisposeTargetData(layout)
        let result = generate(module_ref, machine, scratch, error, destination, optimized, ir_files, sanitize)
        LLVMDisposeTargetMachine(machine)
    return result

fn lower_module(context: ptr[byte], ir: string, text: ptr[byte], scratch: ptr[byte], slot: ptr[ptr[byte]],
                error: ptr[cstring], destination: string, optimized: bool, ir_files: IrFiles, sanitize: bool,
                target: string) -> Result[None, CodegenError]:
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
            Ok(_) => target_module(module_ref, slot, error, scratch, destination, optimized, ir_files, sanitize, target)
            Err(problem) => Err(problem)
        LLVMDisposeModule(module_ref)
    return result

export fn llvm_object(ir: string, destination: string, optimized: bool = true,
                      ir_files: IrFiles = IrFiles {}, sanitize: bool = false,
                      target: string = '') -> Result[None, CodegenError]:
    if destination == '' or destination.contains('\0'):
        return Err(CodegenError { message: 'Native codegen needs a valid object filename' })
    unsafe:
        let context = LLVMContextCreate()
        let text = calloc(ir.len() + 1, 1)
        let scratch = calloc(16, 1)
        # Each output slot stores one native pointer of the target the module names.
        let slot = ptr[ptr[byte]](calloc(1, 8))
        let error = ptr[cstring](calloc(1, 8))
        let result = (text.is_null() or scratch.is_null() or slot.is_null() or error.is_null() ?
            Err(CodegenError { message: 'Native LLVM codegen ran out of memory' }) :
            lower_module(context, ir, text, scratch, slot, error, destination, optimized, ir_files, sanitize, target))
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
