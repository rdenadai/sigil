# The error of `Port.from(x)`, where `type Port = int32 where ...`.
#
# A file that declares a refinement type, or names this record, sees it without an import.
module std.language.refinement

export record RefinementError:
    type_name: string
    message: string
