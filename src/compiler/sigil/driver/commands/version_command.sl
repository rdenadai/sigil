# The text of `--version`. The source preparer generates `version_info` from pyproject.toml and the source commit.
from codegen_driver import llvm_version
from version_info import compiler_version, source_revision

export fn version_text(program: string) -> string:
    return `{program} {compiler_version()}\ncommit: {source_revision()}\nLLVM: {llvm_version()}`
