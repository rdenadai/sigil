/* The compiler asks LLVM to register the family of processors of the target it builds
   for. The symbols are looked for in the library that is loaded, so the compiler
   links against a library of LLVM that does not carry that family and says so,
   instead of failing to link. */

#define _GNU_SOURCE
#include <string.h>

#if defined(_MSC_VER)

/* The compiler of Windows does not run here yet. */
int sigilc_llvm_initialize_target(const char *family) {
    (void)family;
    return 0;
}

#else

#include <dlfcn.h>

typedef void (*sigilc_llvm_initializer)(void);

static sigilc_llvm_initializer find_initializer(const char *name) {
    void *symbol = dlsym(RTLD_DEFAULT, name);
    return (sigilc_llvm_initializer)symbol;
}

/* Registers the family of processors of a target. It returns 1 when the family is
   registered, 0 when this compiler does not know the family, and -1 when the
   library of LLVM does not carry it. */
int sigilc_llvm_initialize_target(const char *family) {
    sigilc_llvm_initializer info;
    sigilc_llvm_initializer target;
    sigilc_llvm_initializer machine;
    sigilc_llvm_initializer printer;
    if (strcmp(family, "aarch64") == 0) {
        info = find_initializer("LLVMInitializeAArch64TargetInfo");
        target = find_initializer("LLVMInitializeAArch64Target");
        machine = find_initializer("LLVMInitializeAArch64TargetMC");
        printer = find_initializer("LLVMInitializeAArch64AsmPrinter");
    } else if (strcmp(family, "x86_64") == 0) {
        info = find_initializer("LLVMInitializeX86TargetInfo");
        target = find_initializer("LLVMInitializeX86Target");
        machine = find_initializer("LLVMInitializeX86TargetMC");
        printer = find_initializer("LLVMInitializeX86AsmPrinter");
    } else {
        return 0;
    }
    if (!info || !target || !machine || !printer) return -1;
    info();
    target();
    machine();
    printer();
    return 1;
}

#endif
