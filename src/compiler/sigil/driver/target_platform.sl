import std.system.env as env

# Every platform the compiler can build for has its answers here: the family of
# processors, the system it runs on, the C compiler that links its programs and
# the archiver that keeps its objects. A new platform is a new line in this
# file, not a new branch spread through the compiler, the driver and the build
# scripts.

# The systems a triple can name. The driver of the compiler links the programs
# of Linux only, so a target of another system is refused with a clear answer.
const SYSTEMS: list[string] = ['linux', 'darwin', 'macos', 'windows', 'freebsd', 'netbsd', 'openbsd', 'wasi', 'emscripten']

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

# The families of processors the compiler knows. The library of LLVM carries one
# backend for each of them, so a target of another family cannot be built for.
const FAMILIES: list[string] = ['x86_64', 'aarch64']

# The system of a triple follows the family: linux, darwin, windows.
export fn system_of(triple: string) -> string:
    for part in triple.split('-'):
        if SYSTEMS.contains(part):
            return part
    return ''

# The environment of a triple follows the system: gnu, musl or msvc.
export fn environment_of(triple: string) -> string:
    let found = false
    for part in triple.split('-'):
        if found:
            return part
        if SYSTEMS.contains(part):
            found := true
    return ''

# Whether the C compiler and the runtime of the host can serve a Linux target of
# their family: they are of the GNU C library.
export fn is_host_environment(triple: string) -> bool:
    let environment = environment_of(triple)
    return environment == '' or environment.starts_with('gnu')

# Whether the compiler knows the family of a triple at all.
export fn is_known_family(triple: string) -> bool:
    return FAMILIES.contains(family_of(triple))

# The C compiler of the target links the program. The environment names it;
# otherwise the triple says which one to use. A target of the family of the
# machine that runs the compiler uses the compiler of that machine.
export fn compiler_of(triple: string, host: string) -> string:
    let named = env.get('SIGIL_TARGET_CC') ?? ''
    if named != '':
        return named
    let family = family_of(triple)
    if family == host:
        return 'cc'
    if family == 'aarch64' and system_of(triple) == 'linux':
        let environment = environment_of(triple)
        return `aarch64-linux-{environment == '' ? 'gnu' : environment}-gcc`
    return 'cc'

# The archiver of the target keeps the same format as the objects it keeps.
export fn archiver_of(triple: string, host: string) -> string:
    let named = env.get('SIGIL_TARGET_AR') ?? ''
    if named != '':
        return named
    let family = family_of(triple)
    if family == host:
        return 'ar'
    if family == 'aarch64' and system_of(triple) == 'linux':
        let environment = environment_of(triple)
        return `aarch64-linux-{environment == '' ? 'gnu' : environment}-ar`
    return 'ar'
