import std.files.io as io

export class BuildPlan:
    pub status: int32 = 0

export fn prepare_build(args: list[string]) -> BuildPlan:
    let plan = BuildPlan()
    if args.len() > 0 and args.get(0) in ['build', 'run']:
        let _ = io.stderr().write_line('Native executable linking requires a Linux build with --llvm-library')
        plan.status := 2
    return plan

export async fn finish_build(plan: BuildPlan) -> int32:
    return plan.status
