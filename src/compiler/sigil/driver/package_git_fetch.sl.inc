from project_manifest import manifest_failure

export record GitRequest:
    name: string
    source: string
    checksum: string
    ranges: list[string] = []

export record FetchedGit:
    source: string
    checksum: string
    version: string

export fn materialize(source: GitRequest) -> Result[FetchedGit, Error]:
    return Err(manifest_failure('sigil.lock', 'native Git materialization requires the Linux LLVM bootstrap', code='E0342'))
