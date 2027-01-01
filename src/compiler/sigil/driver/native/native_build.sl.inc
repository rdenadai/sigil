import std.files.io as io

export class BuildPlan:
    pub status: int32 = 0

export fn prepare_build(args: list[string], legacy: bool = false) -> BuildPlan:
    let plan = BuildPlan()
    if args.len() > 0 and args.get(0) in ['build', 'run']:
        let _ = io.stderr().write_line('Native executable linking requires a Linux build with --llvm-library')
        plan.status := 2
    return plan

export async fn finish_build(plan: BuildPlan) -> int32:
    return plan.status

export class TestPlan:
    pub status: int32 = 0

export fn prepare_tests(args: list[string]) -> TestPlan:
    let suite = TestPlan()
    if args.len() > 0 and args.get(0) == 'test':
        let _ = io.stderr().write_line('Native test execution requires a Linux build with --llvm-library')
        suite.status := 2
    return suite

export async fn finish_tests(suite: TestPlan) -> int32:
    return suite.status
