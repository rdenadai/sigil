from project_manifest import manifest_failure

export fn git_tree_checksum(folder: string) -> Result[string, Error]:
    return Err(manifest_failure(folder, 'native Git cache verification requires the Linux LLVM bootstrap', code='E0342'))

export fn package_sha256(text: string) -> Result[string, Error]:
    return Err(manifest_failure('sigil.lock', 'native SHA-256 requires the Linux LLVM bootstrap', code='E0342'))
