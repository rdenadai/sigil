import std.system.env as env

# Every platform the compiler can build for has its answers here: the family of
# processors, the C compiler that links its programs and the archiver that keeps
# its objects. A new platform is a new line in this file, not a new branch
# spread through the compiler, the driver and the build scripts.

# The family of processors of a triple is the name before the first dash. LLVM
# writes x86-64 with a dash where the platforms write x86_64 with an underscore.
export fn family_of(triple: string) -> string:
    let dash = triple.find('-')
    let name = dash is int64 ? triple.slice(0, dash) : triple
    if name == 'x86-64' or name == 'x86_64' or name == 'amd64':
        return 'x86_64'
    if name == 'aarch64' or name == 'arm64':
        return 'aarch64'
    return name

# The C compiler of the target links the program. The environment names it;
# otherwise the family of the triple says which one to use.
export fn compiler_of(family: string) -> string:
    let named = env.get('SIGIL_TARGET_CC') ?? ''
    if named != '':
        return named
    if family == 'aarch64':
        return 'aarch64-linux-gnu-gcc'
    return 'cc'

# The archiver of the target keeps the same format as the objects it keeps.
export fn archiver_of(family: string) -> string:
    let named = env.get('SIGIL_TARGET_AR') ?? ''
    if named != '':
        return named
    if family == 'aarch64':
        return 'aarch64-linux-gnu-ar'
    return 'ar'
