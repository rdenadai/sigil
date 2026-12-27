from project_manifest import manifest_failure

export record GitRequest:
    name: string
    source: string
    checksum: string
    ranges: list[string] = []
    repository: string = ''
    version: string = ''

export record FetchedGit:
    source: string
    checksum: string
    version: string

export fn materialize(source: GitRequest) -> Result[FetchedGit, Error]:
    return Err(manifest_failure('sigil.lock', 'native Git materialization requires the Linux LLVM bootstrap', code='E0342'))

export record GitIndex:
    commit: string
    content: string

export fn read_git_index(name: string, url: string, commit: string = '') -> Result[GitIndex, Error]:
    return Err(manifest_failure('sigil.lock', 'native registry fetching requires the Linux LLVM bootstrap', code='E0342'))

export fn package_git_command(name: string, operation: string, args: list[string]) -> Result[string, Error]:
    return Err(manifest_failure('sigil.lock', 'native Git commands require the Linux LLVM bootstrap', code='E0342'))

export fn run_native_publish_tests(executable: string, build: string, tree: string) -> int32:
    return -1
