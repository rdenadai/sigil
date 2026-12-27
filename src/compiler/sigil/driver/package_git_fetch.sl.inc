from project_manifest import manifest_failure

export record PinnedGit:
    name: string
    source: string
    checksum: string

export fn materialize(source: PinnedGit) -> Result[None, Error]:
    return Err(manifest_failure('sigil.lock', 'native Git materialization requires the Linux LLVM bootstrap', code='E0342'))
